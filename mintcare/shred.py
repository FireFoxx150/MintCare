"""Secure delete: overwrite one file before removing it, or fill the free space on a disk with random
data and remove the filler. Both run as you, so they need no password. Neither can guarantee erasure on
SSDs, copy-on-write filesystems or in snapshots; the page says so before anything runs."""

import os
from pathlib import Path

from .util import q

SHRED_PASSES = 3
FILLER = ".mintcare-wipe"


def shred_script(path):
    """Overwrite a regular file SHRED_PASSES times, then remove it. Refuses links and folders, so a
    symbolic link can never send the overwrite to the file it points at."""
    path = str(path)
    if os.path.islink(path) or not os.path.isfile(path):
        raise ValueError(path)
    return f"shred -n {SHRED_PASSES} -u -- {q(path)}"


def wipe_free_script(folder):
    """Fill the free space on the disk holding folder with random data, then delete the filler. dd stops
    when the disk is full, which is the point, so its error is not a failure."""
    return (f"f={q(str(Path(folder) / FILLER))}\n"
            f"dd if=/dev/urandom of=\"$f\" bs=1M 2>/dev/null; sync; rm -f \"$f\"; echo 'Free space wiped'")
