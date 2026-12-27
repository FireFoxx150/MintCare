"""Secure delete: overwrite one file before removing it, or fill the free space on a disk with random
data and remove the filler. Both run as you, so they need no password. Neither can guarantee erasure on
SSDs, copy-on-write filesystems or in snapshots; the page says so before anything runs."""

import os
from pathlib import Path

from .i18n import _
from .util import out, q

SHRED_PASSES = 3
FILLER = ".mintcare-wipe"
FILE_MIB = 4095          # FAT32 cannot hold a file of 4 GiB, so the filler is split into files of this size
RESERVE = 1 << 30        # bytes left free, so other programs can still write while the wipe runs


def shred_script(path):
    """Overwrite a regular file SHRED_PASSES times, then remove it. Refuses links, folders and files with
    other names pointing at them (hard links), so an overwrite can't reach a copy the user meant to keep.
    shortcut: the check is made when the script is built, not when shred opens the file; a swap in between
    is not caught."""
    path = str(path)
    if os.path.islink(path) or not os.path.isfile(path) or os.stat(path).st_nlink > 1:
        raise ValueError(path)
    return f"shred -n {SHRED_PASSES} -u -- {q(path)}"


def is_system_volume(folder, root="/"):
    """True if folder is on the disk the system runs from. Filling that disk could stop the system."""
    if os.stat(folder).st_dev == os.stat(root).st_dev:
        return True
    # Btrfs subvolumes (Mint's @ and @home) have their own device numbers; -v leaves the subvolume off the source
    disk, system = (out(["findmnt", "-n", "-v", "-o", "SOURCE", "-T", str(p)]) for p in (folder, root))
    return system.startswith("/dev/") and disk == system


def wipe_free_script(folder, reserve=RESERVE):
    """Fill the free space on the disk holding folder with random data, keeping `reserve` bytes free, then
    delete the filler. The filler goes in a new folder made by mktemp, so no existing file is overwritten, and it
    is removed on exit even when the wipe is cancelled. Running out of space is the expected end; any other
    write error fails the script."""
    d = q(str(folder))
    return (f"d={d}\n"
            f"t=$(mktemp -d \"$d/{FILLER}.XXXXXXXX\") || {{ echo {q(_('Could not create the filler file'))} >&2; exit 1; }}\n"
            "trap 'rm -rf -- \"$t\"' EXIT\n"
            f"n=$(( ($(df -B1 --output=avail -- \"$d\" | tail -n 1) - {reserve}) / 1048576 ))\n"
            f"[ \"$n\" -gt 0 ] || {{ echo {q(_('No free space to wipe'))}; exit 0; }}\n"
            "i=0\n"
            "while [ \"$n\" -gt 0 ]; do\n"
            f"  i=$((i + 1)); c=$n; [ \"$c\" -le {FILE_MIB} ] || c={FILE_MIB}\n"
            "  err=$(dd if=/dev/urandom of=\"$t/$i\" bs=1M count=\"$c\" 2>&1 >/dev/null); rc=$?\n"
            "  case \"$err\" in *'No space left'*) break ;; esac\n"
            "  [ \"$rc\" -eq 0 ] || { echo \"$err\" >&2; exit 1; }\n"
            "  n=$((n - c))\n"
            "done\n"
            f"sync; rm -rf -- \"$t\"; trap - EXIT; echo {q(_('Free space wiped'))}")
