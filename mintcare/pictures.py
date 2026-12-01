"""Similar pictures: pictures that look alike, including rotated and mirrored copies.

Each picture is scaled to a small grey image and given a 64-bit difference hash in each of the eight
orientations a picture can be copied in (four quarter turns, each with and without a mirror). Two pictures
are similar when some orientation of one is within THRESHOLD bits of the other. Edited, cropped or
re-encoded copies usually still match; a heavily changed copy may not.
"""

import os

from .space import _walk

IMAGE_EXTS = (".jpg", ".jpeg", ".png", ".bmp", ".gif", ".webp", ".tif", ".tiff")
SCALE = 32              # each picture is scaled to SCALE x SCALE grey values before hashing
THRESHOLD = 6           # bits that may differ for two pictures to count as similar (out of 64)
BAND_BITS = (9, 9, 9, 9, 9, 9, 10)   # the 64 bits in 7 bands: with THRESHOLD < 7, similar pairs always share a band
MAX_PICTURES = 5000     # a folder full of pictures is cut short here, so memory and time stay bounded
MAX_PIXELS = 100_000_000   # no picture this large is decoded (same limit as the thumbnails)


def grey_rows(data, w, h, rowstride, channels):
    """Rows of grey values (0-255) from raw RGB or RGBA pixel bytes. Alpha is ignored."""
    rows = []
    for y in range(h):
        off = y * rowstride
        row = []
        for x in range(w):
            p = off + x * channels
            row.append((77 * data[p] + 150 * data[p + 1] + 29 * data[p + 2]) >> 8)
        rows.append(row)
    return rows


def _rotate(rows):
    """The grid turned a quarter turn clockwise."""
    return [list(col) for col in zip(*rows[::-1])]


def orientations(rows):
    """The eight orientations of a grid: four quarter turns, each unmirrored and mirrored. The first is the original."""
    out = []
    for base in (rows, [row[::-1] for row in rows]):
        cur = base
        for _i in range(4):
            out.append(cur)
            cur = _rotate(cur)
    return out


def dhash(rows):
    """64-bit difference hash: 8 rows of 8 comparisons between neighbouring samples on a 9 x 8 grid."""
    h, w = len(rows), len(rows[0])
    xs = [(c * (w - 1)) // 8 for c in range(9)]
    ys = [(r * (h - 1)) // 7 for r in range(8)]
    bits = 0
    for y in ys:
        for c in range(8):
            bits = (bits << 1) | (1 if rows[y][xs[c]] > rows[y][xs[c + 1]] else 0)
    return bits


def signature(rows):
    """The difference hash of every orientation of a picture. Index 0 is the picture as it is."""
    return [dhash(g) for g in orientations(rows)]


def distance(a, b):
    return bin(a ^ b).count("1")


def _band_keys(value):
    keys, shift = [], 64
    for i, n in enumerate(BAND_BITS):
        shift -= n
        keys.append((i, (value >> shift) & ((1 << n) - 1)))
    return keys


def group_similar(items):
    """Groups of similar pictures from (key, signature) pairs. Returns lists of keys, two or more in each.

    Candidate pairs come from the bands: two hashes within THRESHOLD bits must agree exactly in at least
    one band, so no similar pair is missed. Each candidate is then checked on the full hash.
    """
    index = {}
    for i, (_key, sig) in enumerate(items):
        for v in sig:
            for bk in _band_keys(v):
                index.setdefault(bk, set()).add(i)
    parent = list(range(len(items)))

    def find(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    for j, (_key, sig) in enumerate(items):
        cands = set()
        for bk in _band_keys(sig[0]):
            cands |= index.get(bk, set())
        for i in cands:
            if i == j:
                continue
            if min(distance(sig[0], v) for v in items[i][1]) <= THRESHOLD:
                parent[find(i)] = find(j)
    groups = {}
    for i in range(len(items)):
        groups.setdefault(find(i), []).append(items[i][0])
    return [g for g in groups.values() if len(g) > 1]


def picture_signature(path):
    """The signature of the picture at `path`, or None when it can't be read or is too large. Needs GdkPixbuf."""
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf, GLib
    fmt, w, h = GdkPixbuf.Pixbuf.get_file_info(path)     # header only
    if fmt is None or w * h > MAX_PIXELS:
        return None
    try:
        pix = GdkPixbuf.Pixbuf.new_from_file_at_scale(path, SCALE, SCALE, False)
    except GLib.Error:
        return None
    data = pix.get_pixels()
    return signature(grey_rows(data, pix.get_width(), pix.get_height(), pix.get_rowstride(), pix.get_n_channels()))


def similar_pictures(roots, min_size=100 << 10, include_hidden=False, progress=None, cancel=lambda: False):
    """Groups of similar pictures under `roots`, in the same shape as space.duplicates():
    [{'size': n, 'files': [(path, mtime)], 'wasted': n}], where 'wasted' is everything but the largest copy."""
    found = []
    for root in roots:
        for dirpath, dirnames, filenames in _walk(root):
            if cancel():
                return []
            if not include_hidden:
                dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for fn in filenames:
                if not include_hidden and fn.startswith("."):
                    continue
                if not fn.lower().endswith(IMAGE_EXTS):
                    continue
                p = os.path.join(dirpath, fn)
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                if st.st_size < min_size:
                    continue
                found.append((p, st.st_mtime, st.st_size))
                if len(found) >= MAX_PICTURES:
                    break
            if len(found) >= MAX_PICTURES:
                break
    items = []
    for n, (p, mtime, size) in enumerate(found):
        if cancel():
            return []
        if progress and n % 20 == 0:
            progress("Comparing", n, len(found))
        sig = picture_signature(p)
        if sig is not None:
            items.append(((p, mtime, size), sig))
    groups = []
    for members in group_similar(items):
        members.sort(key=lambda f: f[1])        # oldest first, as the duplicate list keeps the oldest copy
        sizes = [f[2] for f in members]
        groups.append({"size": max(sizes), "files": [(f[0], f[1]) for f in members],
                       "wasted": sum(sizes) - max(sizes)})
    groups.sort(key=lambda g: -g["wasted"])
    return groups
