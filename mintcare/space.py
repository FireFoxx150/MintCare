"""Disk-space analysis: folder tree + largest files, duplicate finder, Timeshift snapshots.

Everything here runs unprivileged; deleting files moves them to the Trash.
"""

import errno
import hashlib
import json
import os
import shutil
import stat
import time
from dataclasses import dataclass, field
from pathlib import Path

from . import STATE_DIR
from .i18n import _
from .util import out, read

HOME = str(Path.home())
SKIP_SYSTEM = {"/proc", "/sys", "/dev", "/run", "/tmp", "/var/tmp", "/timeshift", "/snap", "/lost+found"}
MIN_NODE = 1 << 20          # files smaller than 1 MB are folded into "(small files)"


@dataclass
class Node:
    name: str
    path: str
    size: int = 0
    is_dir: bool = True
    children: list = field(default_factory=list)
    small: int = 0          # bytes in files < MIN_NODE directly inside this dir
    files: int = 0


def scan_tree(root, progress=None, cancel=lambda: False, one_fs=True):
    """Walk root and build a size tree. Returns (tree, largest_files)."""
    root = os.path.abspath(root)
    try:
        dev = os.stat(root).st_dev
    except OSError:
        return Node(os.path.basename(root) or root, root), []
    big = []                # (size, path, mtime)
    seen_inodes = set()
    count = [0]
    last = [time.monotonic()]

    def walk(path, name):
        node = Node(name, path)
        try:
            it = os.scandir(path)
        except OSError:
            return node
        with it:
            for e in it:
                if cancel():
                    break
                try:
                    st = e.stat(follow_symlinks=False)
                except OSError:
                    continue
                if stat.S_ISDIR(st.st_mode):
                    if (one_fs and st.st_dev != dev) or e.path in SKIP_SYSTEM:
                        continue
                    child = walk(e.path, e.name)
                    node.size += child.size
                    node.files += child.files
                    if child.size:
                        node.children.append(child)
                elif stat.S_ISREG(st.st_mode):
                    if st.st_nlink > 1:
                        key = (st.st_dev, st.st_ino)
                        if key in seen_inodes:
                            continue
                        seen_inodes.add(key)
                    sz = st.st_blocks * 512
                    node.size += sz
                    node.files += 1
                    count[0] += 1
                    if sz >= MIN_NODE:
                        node.children.append(Node(e.name, e.path, sz, False))
                        if sz >= 50 * MIN_NODE:
                            big.append((sz, e.path, st.st_mtime))
                    else:
                        node.small += sz
        node.children.sort(key=lambda n: -n.size)
        if progress and time.monotonic() - last[0] > 0.25:
            last[0] = time.monotonic()
            progress(count[0], path)
        return node

    tree = walk(root, os.path.basename(root) or root)
    big.sort(reverse=True)
    return tree, big[:200]


def find(tree, path):
    """Locate the node for path inside tree (or None)."""
    if tree.path == path:
        return tree
    for c in tree.children:
        if c.is_dir and (path == c.path or path.startswith(c.path + os.sep)):
            return find(c, path)
    return None


# ------------------------------------------------------------------ duplicates

def _hash(path, limit=None, chunk=1 << 20, cancel=lambda: False, tick=None):
    h = hashlib.blake2b(digest_size=20)
    with open(path, "rb") as f:
        if limit:
            h.update(f.read(limit))
            try:
                f.seek(-limit, os.SEEK_END)
                h.update(f.read(limit))
            except OSError:
                pass
        else:
            while True:
                if cancel():
                    raise InterruptedError
                b = f.read(chunk)
                if not b:
                    break
                h.update(b)
                if tick:
                    tick(len(b))
    return h.hexdigest()


MAX_DEPTH = 200     # folder levels walked; a deeper tree is refused rather than walked part way


def _walk(top):
    """os.walk(top) without recursion: no Python recursion limit, and only one folder's listing is held at a time.

    Symbolic links are never followed. Unlike os.walk, a link to a folder is listed with the files, not the
    folders. The caller may prune the dirnames list it is given.
    """
    stack = [(top, 0)]
    while stack:
        path, depth = stack.pop()
        if depth > MAX_DEPTH:
            raise OSError(_("Folders are nested too deeply to scan."))
        dirs, files = [], []
        try:
            with os.scandir(path) as it:
                for entry in it:
                    try:
                        is_dir = entry.is_dir(follow_symlinks=False)
                    except OSError:
                        is_dir = False
                    (dirs if is_dir else files).append(entry.name)
        except OSError:
            continue
        yield path, dirs, files
        stack.extend((os.path.join(path, d), depth + 1) for d in reversed(dirs))


def duplicates(roots, min_size=1 << 20, include_hidden=False, progress=None, cancel=lambda: False):
    """Groups of identical files: [{'size': n, 'files': [(path, mtime)], 'wasted': n}]."""
    by_size, inodes = {}, set()
    scanned = 0
    for root in roots:
        for dirpath, dirnames, filenames in _walk(root):
            if cancel():
                return []
            if not include_hidden:
                dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for fn in filenames:
                if not include_hidden and fn.startswith("."):
                    continue
                p = os.path.join(dirpath, fn)
                try:
                    st = os.lstat(p)
                except OSError:
                    continue
                if not stat.S_ISREG(st.st_mode) or st.st_size < min_size:
                    continue
                key = (st.st_dev, st.st_ino)
                if key in inodes:          # hard link to a file we already have
                    continue
                inodes.add(key)
                by_size.setdefault(st.st_size, []).append((p, st.st_mtime))
                scanned += 1
                if progress and scanned % 500 == 0:
                    progress("Listing", scanned, 0)
    candidates = [(size, v) for size, v in by_size.items() if len(v) > 1]
    total = sum(size * len(v) for size, v in candidates) or 1
    done = [0]
    last = [0.0]

    def tick(n):
        done[0] += n
        if progress and time.monotonic() - last[0] > 0.2:
            last[0] = time.monotonic()
            progress("Comparing", done[0], total)
    groups = []
    try:
        for size, files in candidates:
            if cancel():
                return []
            partial = {}
            for p, m in files:
                try:
                    partial.setdefault(_hash(p, limit=64 * 1024), []).append((p, m))
                except OSError:
                    pass
            for same in partial.values():
                if len(same) < 2:
                    tick(size * len(same))      # ruled out without reading the whole file
                    continue
                full = {}
                for p, m in same:
                    try:
                        if size > 128 * 1024:
                            full.setdefault(_hash(p, cancel=cancel, tick=tick), []).append((p, m))
                        else:
                            full.setdefault(_hash(p), []).append((p, m))
                            tick(size)
                    except OSError:
                        tick(size)
                for grp in full.values():
                    if len(grp) > 1:
                        grp.sort(key=lambda x: (x[1], len(x[0])))   # oldest first = the one we keep
                        groups.append({"size": size, "files": grp, "wasted": size * (len(grp) - 1)})
    except InterruptedError:
        return []
    groups.sort(key=lambda g: -g["wasted"])
    return groups


DUP_DEFAULT_DIRS = ["Desktop", "Documents", "Downloads", "Music", "Pictures", "Videos"]


def default_dup_roots():
    from gi.repository import GLib
    dirs = []
    for d in (GLib.UserDirectory.DIRECTORY_DESKTOP, GLib.UserDirectory.DIRECTORY_DOCUMENTS,
              GLib.UserDirectory.DIRECTORY_DOWNLOAD, GLib.UserDirectory.DIRECTORY_MUSIC,
              GLib.UserDirectory.DIRECTORY_PICTURES, GLib.UserDirectory.DIRECTORY_VIDEOS):
        p = GLib.get_user_special_dir(d)
        if p and os.path.isdir(p) and p != HOME and p not in dirs:
            dirs.append(p)
    return dirs or [HOME]


def downloads_dir():
    from gi.repository import GLib
    return GLib.get_user_special_dir(GLib.UserDirectory.DIRECTORY_DOWNLOAD) or os.path.join(HOME, "Downloads")


def old_downloads(folder=None, min_size=10 << 20, days=90, now=None):
    """[(size, path, last_used)] for big files in Downloads not opened or changed for `days`, biggest first.

    "Last used" is the later of access and modification time; Linux updates access time at most daily
    (relatime), which is plenty for a months-long threshold.
    """
    folder = folder or downloads_dir()
    now = now or time.time()
    found = []
    for dirpath, dirnames, files in _walk(folder):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for f in files:
            p = os.path.join(dirpath, f)
            try:
                st = os.stat(p, follow_symlinks=False)
            except OSError:
                continue
            last = max(st.st_atime, st.st_mtime)
            if stat.S_ISREG(st.st_mode) and st.st_size >= min_size and now - last > days * 86400:
                found.append((st.st_size, p, last))
    return sorted(found, reverse=True)


def file_types(folder):
    """[(kind, bytes)] for the files under folder, biggest first. Kinds are those of file_kind(); hidden folders are skipped."""
    totals = {}
    for dirpath, dirnames, files in os.walk(folder):
        dirnames[:] = [d for d in dirnames if not d.startswith(".")]
        for f in files:
            p = os.path.join(dirpath, f)
            try:
                st = os.stat(p, follow_symlinks=False)
            except OSError:
                continue
            if stat.S_ISREG(st.st_mode):
                kind = file_kind(p)
                totals[kind] = totals.get(kind, 0) + st.st_size
    return sorted(totals.items(), key=lambda kv: kv[1], reverse=True)


def trash(path):
    """Move to the Trash (reversible). Raises on failure."""
    from gi.repository import Gio
    Gio.File.new_for_path(path).trash(None)


# ------------------------------------------------------------------ timeshift

def _ts_config():
    try:
        return json.loads(read("/etc/timeshift/timeshift.json") or "{}")
    except ValueError:
        return {}


def snapshot_dir():
    cfg = _ts_config()
    uuid = cfg.get("backup_device_uuid", "")
    if not uuid:
        return None
    root_uuid = out(["findmnt", "-no", "UUID", "/"])
    if uuid == root_uuid:
        base = "/timeshift"
    else:
        mnt = out(["findmnt", "-rno", "TARGET", "-S", f"UUID={uuid}"]).splitlines()
        base = os.path.join(mnt[0], "timeshift") if mnt else None
    d = os.path.join(base, "snapshots") if base else None
    return d if d and os.path.isdir(d) else None


def timeshift_free():
    """Free bytes on the drive that holds Timeshift's snapshots, or None if that drive isn't mounted."""
    d = snapshot_dir()
    return shutil.disk_usage(d).free if d else None


def snapshots():
    """List Timeshift rsync snapshots, newest first. Returns (list, note)."""
    cfg = _ts_config()
    if not cfg:
        return [], _("Timeshift is not set up.")
    if cfg.get("btrfs_mode") == "true":
        return [], _("BTRFS snapshots are managed inside Timeshift.")
    d = snapshot_dir()
    if not d:
        return [], _("The Timeshift backup drive isn't mounted, so snapshots can't be listed here.")
    res = []
    for name in sorted(os.listdir(d), reverse=True):
        info_p = os.path.join(d, name, "info.json")
        try:
            info = json.loads(Path(info_p).read_text())
        except (OSError, ValueError):
            continue
        res.append({
            "name": name,
            "created": float(info.get("created", 0) or 0),
            "tags": info.get("tags", "").split(),
            "comment": info.get("comments", ""),
            "files": int(info.get("file_count", 0) or 0),
            "size": int(info.get("snapshot_size", 0) or 0),
        })
    if res:
        res[0]["latest"] = True
    return res, ""


SNAPSHOT_KEEP = 5                   # shortcut: a fixed count of MintCare snapshots, upgrade to a size budget if needed
MINTCARE_NOTE = "MintCare:"         # the comment MintCare gives every snapshot it takes


def older_mintcare_snapshots(snaps, keep=SNAPSHOT_KEEP):
    """Names of MintCare's own snapshots beyond the newest `keep`. Snapshots you commented yourself are left out."""
    mine = [s["name"] for s in snaps if s["comment"].startswith(MINTCARE_NOTE)]
    return mine[keep:]


def timeshift_summary():
    cfg = _ts_config()
    sched = [k[9:] for k, v in cfg.items() if k.startswith("schedule_") and v == "true"]
    keep = {k[6:]: cfg[k] for k in cfg if k.startswith("count_") and k[6:] in sched}
    return {"schedule": sched, "keep": keep, "base_size": int(cfg.get("snapshot_size", 0) or 0)}


def snapshot_root(name, base=None):
    """The folder holding a Timeshift rsync snapshot's copy of the system (readable without root)."""
    return os.path.join(base or snapshot_dir() or "", name, "localhost")


PIN_DIR = STATE_DIR                 # root-owned: only the trust step writes here
PIN_NAME = "timeshift-device"


def pinned_serial():
    """Serial of the backup drive the user trusted, or ''."""
    return read(os.path.join(PIN_DIR, PIN_NAME))


def drive_serial(path):
    """Serial of the disk under the filesystem holding path, or ''. Needs no root."""
    dev = out(["findmnt", "-no", "SOURCE", "--target", path])
    if not dev:
        return ""
    # -s walks from the partition (or mapper device) up to its disk, which is the one with a serial
    return next((s.strip() for s in out(["lsblk", "-rsno", "SERIAL", dev]).splitlines() if s.strip()), "")


def _not_trusted():
    return _("The backup drive isn't the one you trusted, so nothing was restored.")


def _pin_error(root, pinned):
    """Why a restore from root must be refused, or '' if it may go ahead."""
    if not pinned:
        return _("No backup drive is trusted yet. Use Trust this drive first, then restore again.")
    return "" if drive_serial(root) == pinned else _not_trusted()


def _pin_fn(root, pinned):
    """Shell function, true while the disk under root still has the pinned serial. The restore script
    calls it before each copy, so a drive swapped in after the check above is still refused."""
    from .util import q
    return (f'pin_ok() {{ [ "$(lsblk -rsno SERIAL "$(findmnt -no SOURCE --target {q(root)})" | grep -m1 . '
            f"| sed 's/^[[:space:]]*//;s/[[:space:]]*$//')\" = {q(pinned)} ]; }}")


def trust_script(serial):
    """Root step recording serial as the trusted backup drive. It writes only the pin file."""
    from .util import q
    serial = serial.strip()
    if not serial:
        raise ValueError(_("Couldn't read this drive's serial number, so it can't be trusted."))
    path = os.path.join(PIN_DIR, PIN_NAME)
    return f"mkdir -p {q(PIN_DIR)} && printf '%s\\n' {q(serial)} > {q(path)} && chmod 0644 {q(path)}"


def _has_file_caps(path):
    """True if the file has Linux file capabilities, which grant privilege as setuid does."""
    try:
        os.getxattr(path, "security.capability")
    except OSError as e:
        return e.errno not in (errno.ENODATA, errno.ENOTSUP)   # no such attribute, or no xattr support
    return True


NOLINKS_FN = 'nolinks() { for d in "$@"; do if [ -L "$d" ]; then return 1; fi; done; return 0; }'
# Run as root just before each copy, on the source itself: a plain file, no setuid or setgid bit, no file
# capabilities. The unprivileged check ran earlier, and the snapshot could have changed since. Python is used
# because it reads capabilities without an extra tool.
SRC_CHECK_PY = ("import errno, os, stat, sys\n"
                "p = sys.argv[1]\n"
                "s = os.stat(p, follow_symlinks=False)\n"
                "ok = stat.S_ISREG(s.st_mode) and not s.st_mode & (stat.S_ISUID | stat.S_ISGID)\n"
                "try:\n"
                "    os.getxattr(p, 'security.capability')\n"
                "    ok = False\n"
                "except OSError as e:\n"
                "    ok = ok and e.errno in (errno.ENODATA, errno.ENOTSUP, errno.EOPNOTSUPP)\n"
                "sys.exit(0 if ok else 1)\n")


def _folders_above(path):
    """Every folder above path, nearest first, up to but not including /."""
    folders, folder = [], os.path.dirname(path)
    while folder not in ("", "/"):
        folders.append(folder)
        folder = os.path.dirname(folder)
    return folders


def restore_file_script(name, paths, base=None):
    """Root script putting files from a Timeshift snapshot back where they were. The current file is
    kept beside it as NAME.~1~ (cp --backup=numbered). Raises ValueError for anything that isn't a
    regular file inside the snapshot, or grants privilege (setuid, setgid or file capabilities), and
    unless the trusted backup drive holds the snapshot. No -a: the copy keeps root's ownership and
    drops the snapshot's setuid bits, but keeps its read, write and execute bits. Before each copy the
    script refuses if a folder above the destination has become a symbolic link."""
    from .util import q
    root = os.path.realpath(snapshot_root(name, base))
    pinned = pinned_serial()
    err = _pin_error(root, pinned)
    if err:
        raise ValueError(err)
    lines = []
    for p in paths:
        real = os.path.realpath(p)
        if not real.startswith(root + os.sep) or not os.path.isfile(real):
            raise ValueError(f"{p} isn't a file inside snapshot {name}")
        if os.stat(real).st_mode & (stat.S_ISUID | stat.S_ISGID):
            raise ValueError(_("{0} has the setuid or setgid bit set, so it is not restored.").format(p))
        if _has_file_caps(real):
            raise ValueError(_("{0} has file capabilities set, so it is not restored.").format(p))
        dest = "/" + os.path.relpath(real, root)
        guard = f"pin_ok || {{ echo {q(_not_trusted())} >&2; exit 1; }}"   # checked again right before the copy
        blocked = _("{0} is reached through a symbolic link, so it is not restored.").format(dest)
        changed = _("{0} is no longer a plain file without special privileges, so it is not restored.").format(p)
        links = " ".join(q(d) for d in _folders_above(dest))
        # any failed step ends the script, so a failed copy is never followed by a success message
        lines.append(f"{guard}; nolinks {links} || {{ echo {q(blocked)} >&2; exit 1; }}; "
                     f"srcok {q(real)} || {{ echo {q(changed)} >&2; exit 1; }}; "
                     f"mkdir -p {q(os.path.dirname(dest))} && cp --no-preserve=ownership "
                     f"--preserve=timestamps --backup=numbered -- {q(real)} {q(dest)} "
                     f"&& echo {q('Restored ' + dest)} || exit 1")
    if not lines:
        return ""
    srcok = f"srcok() {{ python3 -I -c {q(SRC_CHECK_PY)} \"$1\"; }}"
    return "\n".join([_pin_fn(root, pinned), NOLINKS_FN, srcok] + lines)


def delete_snapshot_script(name):
    from .util import q
    return f"timeshift --delete --snapshot {q(name)} --scripted --yes"


FILE_KINDS = {
    "video": {".mp4", ".mkv", ".avi", ".mov", ".webm", ".wmv", ".m4v", ".mpg", ".mpeg"},
    "image": {".jpg", ".jpeg", ".png", ".gif", ".webp", ".tif", ".tiff", ".bmp", ".heic", ".raw", ".cr2", ".nef", ".dng"},
    "audio": {".mp3", ".flac", ".wav", ".ogg", ".m4a", ".aac", ".opus"},
    "archive": {".zip", ".tar", ".gz", ".tgz", ".bz2", ".xz", ".7z", ".rar", ".zst"},
    "disk": {".iso", ".img", ".qcow2", ".vdi", ".vmdk", ".vhd", ".vhdx", ".dmg"},
}


def file_kind(path):
    """Filter category for a file, from its extension: video, image, audio, archive, disk or other."""
    ext = os.path.splitext(path)[1].lower()
    return next((kind for kind, exts in FILE_KINDS.items() if ext in exts), "other")
