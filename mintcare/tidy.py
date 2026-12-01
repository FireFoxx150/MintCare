"""Tidy-up finders: empty folders, and files whose name doesn't match what they contain.

Nothing here changes a file. The Disk space page moves chosen empty folders to the Trash; a mislabelled file is
only reported, because renaming a file is the user's decision.
"""

import os

from .i18n import N_
from .space import _walk

MAX_FOLDERS = 20000     # results and walks are capped so a huge tree stays responsive
MAX_FILES = 50000

# Only formats with a clear, fixed signature at the start of the file. A file is reported when its name says one
# format and its first bytes say another. Names with no entry here (and containers such as .zip, .docx) are never
# reported.
SIGNATURES = {
    N_("PNG picture"): (b"\x89PNG\r\n\x1a\n",),
    N_("JPEG picture"): (b"\xff\xd8\xff",),
    N_("GIF picture"): (b"GIF87a", b"GIF89a"),
    N_("PDF document"): (b"%PDF-",),
}
EXT_KIND = {
    ".png": "PNG picture",
    ".jpg": "JPEG picture",
    ".jpeg": "JPEG picture",
    ".gif": "GIF picture",
    ".pdf": "PDF document",
}


def find_empty_folders(root, include_hidden=False, cancel=lambda: False):
    """Folders under `root` that hold nothing, or only other empty folders, deepest first.

    Hidden entries always count as contents, so a folder holding only a hidden file (such as a .git folder) is
    never reported. include_hidden only decides whether hidden folders that are empty are listed. The root itself
    is never listed, and symbolic links are never followed.
    """
    empty = set()
    found = []
    stack = [(root, False)]
    while stack:
        if cancel():
            return []
        path, post = stack.pop()
        if not post:
            stack.append((path, True))
            try:
                for e in os.scandir(path):
                    if e.is_dir(follow_symlinks=False):
                        stack.append((e.path, False))
            except OSError:
                pass
            continue
        try:
            entries = list(os.scandir(path))
        except OSError:
            continue
        if not all(_is_empty_child(e, empty) for e in entries):
            continue
        if path == root:
            continue
        empty.add(path)
        if not include_hidden and os.path.basename(path).startswith("."):
            continue
        found.append(path)
        if len(found) >= MAX_FOLDERS:
            break
    return found


def _is_empty_child(entry, empty):
    """True when a directory entry is an empty folder already seen. Anything else makes the parent non-empty."""
    try:
        return entry.is_dir(follow_symlinks=False) and entry.path in empty
    except OSError:
        return False


def _visible(name, include_hidden):
    return include_hidden or not name.startswith(".")


def _kind_from_bytes(head):
    for kind, sigs in SIGNATURES.items():
        if any(head.startswith(s) for s in sigs):
            return kind
    return None


def find_mislabelled(roots, include_hidden=False, cancel=lambda: False):
    """Files whose extension says one format and whose first bytes say another.
    Returns [(path, extension, detected_kind)]."""
    found = []
    seen = 0
    for root in roots:
        for dirpath, dirnames, filenames in _walk(root):
            if cancel():
                return []
            if not include_hidden:
                dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for fn in filenames:
                if not _visible(fn, include_hidden):
                    continue
                ext = os.path.splitext(fn)[1].lower()
                if ext not in EXT_KIND:
                    continue
                seen += 1
                if seen > MAX_FILES:
                    return found
                p = os.path.join(dirpath, fn)
                try:
                    with open(p, "rb") as f:
                        head = f.read(16)
                except OSError:
                    continue
                kind = _kind_from_bytes(head)
                if kind is not None and kind != EXT_KIND[ext]:
                    found.append((p, ext, kind))
    return found
