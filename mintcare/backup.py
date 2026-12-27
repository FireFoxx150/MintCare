"""Home-folder backup with rsync snapshots (hard-linked, so unchanged files take no extra space),
plus export/import of MintCare settings. Runs as you; no root needed.

Layout: <destination>/MintCare-backups/<computer>/<YYYY-MM-DD_HH-MM>/<folders…>
"""

import contextlib
import errno
import fcntl
import fnmatch
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import time
from pathlib import Path

from gi.repository import GLib

from .i18n import _, ngettext
from . import __version__
from .util import has_cmd, human, out, run

HOME = Path.home()
DEFAULT_EXCLUDES = [".cache", "node_modules", "__pycache__", ".venv", "venv", "*.tmp", ".Trash-*",
                    ".local/share/Trash", ".thumbnails"]
TIMER = "mintcare-backup.timer"
SERVICE = "mintcare-backup.service"
NO_HARDLINKS = {"vfat", "exfat", "msdos"}
DATED = re.compile(r"\d{4}-\d\d-\d\d_\d\d-\d\d")      # a snapshot folder's name: 2026-11-15_10-30


def default_folders():
    dirs = []
    for d in (GLib.UserDirectory.DIRECTORY_DOCUMENTS, GLib.UserDirectory.DIRECTORY_PICTURES,
              GLib.UserDirectory.DIRECTORY_DESKTOP, GLib.UserDirectory.DIRECTORY_MUSIC,
              GLib.UserDirectory.DIRECTORY_VIDEOS):
        p = GLib.get_user_special_dir(d)
        if p and os.path.isdir(p) and p != str(HOME):
            dirs.append(p)
    return dirs


def config():
    from . import maintenance
    b = maintenance.load_settings().get("backup") or {}
    b.setdefault("dest", "")
    b.setdefault("folders", default_folders())
    b.setdefault("frequency", "weekly")
    b.setdefault("keep", 8)
    b.setdefault("retention", "last")                # "last" keeps the newest `keep`; "gfs" keeps daily/weekly/monthly
    b.setdefault("excludes", DEFAULT_EXCLUDES)
    b.setdefault("enabled", False)
    return b


def save_config(b):
    from . import maintenance
    st = maintenance.load_settings()
    st["backup"] = b
    maintenance.save_settings(st)


def root(dest):
    return Path(dest) / "MintCare-backups" / socket.gethostname()


def snapshots(dest):
    r = root(dest)
    if not r.is_dir():
        return []
    snaps = sorted([p for p in r.iterdir() if DATED.fullmatch(p.name) and p.is_dir()], reverse=True)
    return snaps


def incomplete(dest):
    """Copies rsync could not finish, newest first. Kept apart from snapshots(), so they never replace a complete one."""
    r = root(dest)
    if not r.is_dir():
        return []
    return sorted((p for p in r.iterdir() if p.suffix == ".incomplete" and DATED.fullmatch(p.stem) and p.is_dir()),
                  reverse=True)


def fstype(path):
    return out(["findmnt", "-n", "-o", "FSTYPE", "-T", str(path)])


def check_destination(dest):
    """[(level, text)] — problems with a chosen destination."""
    issues = []
    if not dest:
        return [("warn", _("No backup destination chosen yet"))]
    p = Path(dest)
    if not p.is_dir():
        return [("fail", _("{0} isn't available — is the drive connected and mounted?").format(dest))]
    if not os.access(p, os.W_OK):
        issues.append(("fail", _("You can't write to {0}").format(dest)))
    try:
        if os.stat(p).st_dev == os.stat(HOME).st_dev:
            issues.append(("warn", _("This folder is on the same drive as your home folder — if that drive fails, "
                                   "the backup goes with it. Choose another drive.")))
    except OSError:
        pass
    fs = fstype(p)
    if fs in NO_HARDLINKS:
        issues.append(("info", _("The drive uses {0}, which can't hard-link files, so every snapshot is a full copy. ext4 or NTFS saves a lot of space.").format(fs)))
    free = shutil.disk_usage(p).free if p.is_dir() else 0
    issues.append(("ok", _('{0} free on the destination ({1})').format(human(free), fs or _('unknown filesystem'))))
    return issues


def estimate(folders, excludes=DEFAULT_EXCLUDES):
    """Bytes a backup of these folders would copy, leaving out what the excludes skip (close to what rsync does)."""
    from .util import dir_size
    return sum(dir_size(f, lambda p, f=f: _skipped(p, f, excludes)) for f in folders if os.path.isdir(f))


def _skipped(path, folder, excludes):
    """Whether an exclude pattern leaves this path out. A pattern with a slash is matched against the path inside
    the folder being backed up; one without a slash is matched against each name, as rsync matches it."""
    rel, name = os.path.relpath(path, folder), os.path.basename(path)
    for pat in excludes:
        if "/" in pat:
            if rel == pat or rel.endswith("/" + pat):
                return True
        elif fnmatch.fnmatchcase(name, pat):
            return True
    return False


SOURCES_FILE = ".mintcare-sources.json"      # written into each snapshot: the folder each stored key came from


def _within(path, root):
    """True if path is root or inside it, by its text (so /home/matthew2 is not inside /home/matthew). Keys and
    snapshot records use this, so a symlinked folder keeps the key it was recorded under."""
    p, r = os.path.abspath(path), os.path.abspath(root)
    return p == r or p.startswith(r.rstrip(os.sep) + os.sep)


def _under(path, root):
    """As _within, but with real paths: a link can't make a folder look outside a backup it is in."""
    return _within(os.path.realpath(path), os.path.realpath(root))


def _in_home(folder):
    """True for folders inside HOME, not HOME itself: its key would be ".", which matches no path in a snapshot."""
    return _within(folder, HOME) and os.path.abspath(folder) != str(HOME)


@contextlib.contextmanager
def _backup_lock(r):
    """An exclusive lock on the destination for the whole backup. Yields True, or False if another backup holds
    it. A drive that has no locks (some network shares) is used without one, and yields None: no lock is no reason to
    never back up."""
    with open(r / ".lock", "w") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as e:
            yield None if e.errno in (errno.ENOLCK, errno.EOPNOTSUPP, errno.ENOSYS, errno.EINVAL) else False
            return
        yield True


def run_backup(b=None, progress=lambda pct, text: None, cancel=lambda: False):
    """Make one snapshot. Returns {'ok', 'snapshot', 'transferred', 'files', 'error'}, 'skipped' when
    rsync could not copy some files, and 'warning' when some disappeared while it ran."""
    b = b or config()
    problems = [t for lvl, t in check_destination(b["dest"]) if lvl == "fail"]
    if problems:
        return {"ok": False, "error": problems[0]}
    folders = [f for f in b["folders"] if os.path.isdir(f)]
    if not folders:
        return {"ok": False, "error": _("None of the chosen folders exist")}
    if any(_under(b["dest"], f) for f in folders):          # a backup that copies itself grows without end
        return {"ok": False, "error": _("The backup drive is inside a folder being backed up. Choose another drive.")}
    r = root(b["dest"])
    r.mkdir(parents=True, exist_ok=True)
    with _backup_lock(r) as locked:
        if locked is False:
            return {"ok": False, "error": _("Another backup to this drive is already running")}
        if locked:      # no other backup can be running, so these were left by a crash or a power cut
            for p in r.iterdir():
                if p.suffix == ".partial" and DATED.fullmatch(p.stem):
                    shutil.rmtree(p, ignore_errors=True)
        return _backup_once(b, folders, r, progress, cancel)


def _backup_once(b, folders, r, progress, cancel):
    prev = snapshots(b["dest"])
    name = time.strftime("%Y-%m-%d_%H-%M")
    target = r / name
    partial = r / (name + ".partial")
    if target.exists() or partial.exists() or (r / (name + ".incomplete")).exists():
        return {"ok": False, "error": _("A backup was already made this minute. Try again in a minute.")}
    fs = fstype(b["dest"])
    args = ["rsync", "-rlt" if fs in NO_HARDLINKS | {"ntfs", "ntfs3", "fuseblk"} else "-a", "--relative",
            "--delete", "--info=progress2", "--no-inc-recursive", "--stats", "--human-readable"]
    if fs not in NO_HARDLINKS:         # an incomplete copy is a link source too, or each retry copies everything again
        args += [f"--link-dest={p}" for p in prev[:1] + incomplete(b["dest"])[:1]]
    for ex in b.get("excludes", DEFAULT_EXCLUDES):
        args.append(f"--exclude={ex}")
    # "/home/you/./Documents" makes --relative keep just "Documents/…" inside the snapshot
    args += [f"{HOME}/./{os.path.relpath(f, HOME)}" if _in_home(f) else f for f in folders]
    args.append(str(partial) + "/")
    proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1)
    stats, tail, skipped = {}, [], []
    for line in proc.stdout:
        if cancel():
            proc.terminate()
            break
        m = re.search(r"(\d+)%\s+(\S+/s)", line)
        if m:
            progress(int(m.group(1)), f"{m.group(1)}% · {m.group(2)}")
        for key, label in (("files", "Number of regular files transferred"),
                           ("transferred", "Total transferred file size")):
            if line.startswith(label):
                stats[key] = line.split(":", 1)[1].strip().split(" bytes")[0]
        if line.startswith("rsync: ") and "failed" in line:      # a file rsync could not copy
            skipped.append(line.split('"')[1] if '"' in line else line.strip())
        tail = (tail + [line.rstrip()])[-6:]
    rc = proc.wait()
    proc.stdout.close()                # the pipe stays open otherwise, and Python warns about it
    if cancel():
        shutil.rmtree(partial, ignore_errors=True)
        return {"ok": False, "error": "Cancelled"}
    complete = rc in (0, 24)           # 24: files deleted while rsync ran, which is routine in a home folder in use
    if not complete and rc != 23:      # 23 leaves an incomplete copy, kept below; anything else is a failure
        shutil.rmtree(partial, ignore_errors=True)       # a failed copy is not a snapshot
        return {"ok": False, "error": _('rsync failed (exit {0}): ').format(rc) + " ".join(tail[-2:])}
    try:       # where each key came from; written before the rename, so a snapshot that is listed always has it
        (partial / SOURCES_FILE).write_text(json.dumps({_key(f): f for f in folders}))
    except OSError as e:
        shutil.rmtree(partial, ignore_errors=True)
        return {"ok": False, "error": _("Could not finish the backup: {0}").format(e.strerror or e)}
    if complete:
        partial.rename(target)
        old = snapshots(b["dest"])
        if b.get("retention") == "gfs":
            keep = keep_plan([p.name for p in old])
            drop = [p for p in old if DATED.fullmatch(p.name) and p.name not in keep]
        else:
            drop = old[max(1, int(b.get("keep", 8))):]      # never prune down to nothing
        for p in drop:
            shutil.rmtree(p, ignore_errors=True)
        (r / "latest").unlink(missing_ok=True)
        try:
            (r / "latest").symlink_to(target.name)
        except OSError:
            pass
    else:
        # Exit 23: some files are missing from this copy. It is kept under a name snapshots() does not list, so it
        # cannot displace the last complete snapshot: no complete one is pruned and latest is left alone.
        target = r / (name + ".incomplete")
        partial.rename(target)
    unfinished = incomplete(b["dest"])
    oldest = min((p.name for p in snapshots(b["dest"])), default="") if complete else ""
    for i, p in enumerate(unfinished):       # beyond the limit, or older than every complete backup still kept
        if i >= max(1, int(b.get("keep", 8))) or p.stem < oldest:
            shutil.rmtree(p, ignore_errors=True)
    result = {"ok": complete, "snapshot": str(target), "files": stats.get("files", "?"),
              "transferred": stats.get("transferred", "?"), "ts": time.time()}
    if rc == 24:
        result["warning"] = _("Some files disappeared during the backup and were left out")
    elif not complete:
        result["skipped"] = skipped
        result["error"] = (ngettext("{0} file could not be copied, so this backup is incomplete.",
                                    "{0} files could not be copied, so this backup is incomplete.",
                                    len(skipped)).format(len(skipped))
                           if skipped else _("Some files could not be copied, so this backup is incomplete."))
        if prev:
            result["error"] += " " + _("The last complete backup was kept.")
    from . import maintenance
    stored = {k: v for k, v in result.items() if k != "skipped"}      # file names stay out of the state file
    try:
        (maintenance.STATE / "last-backup.json").write_text(json.dumps(stored))
    except OSError:
        pass
    maintenance.record("backup", _('Backed up {0} folder(s) to {1}').format(len(folders), b['dest']), complete,
                       result.get("error") or result.get("warning") or _('{0} files changed').format(result['files']))
    return result


def _key(folder):
    """How a backed-up folder is stored inside a snapshot: relative to home, or its full path without
    the leading slash for folders elsewhere."""
    return os.path.relpath(folder, HOME) if _in_home(folder) else folder.lstrip("/")


def _sources(snapshot):
    """The {key: folder} record a snapshot wrote when it was made, or None for snapshots made before it existed.
    The drive can be edited elsewhere, so a record is used only if every folder ends in its key, as _key() makes
    them: files shown under Documents can then only go to a Documents."""
    try:
        data = json.loads((Path(snapshot) / SOURCES_FILE).read_text())
    except (OSError, ValueError):
        return None
    ok = isinstance(data, dict) and all(
        isinstance(v, str) and k.strip("/") and ".." not in v.split("/") and v.startswith("/")
        and v.rstrip("/").endswith("/" + k.rstrip("/")) for k, v in data.items())
    return data if ok else None


def _origin(rel, folders, sources=None):
    """Where a path inside a snapshot came from. The snapshot's own record is used when it has one; otherwise
    the folders chosen now. A path that matches neither raises ValueError rather than being guessed."""
    mapping = sources if sources is not None else {_key(f): f for f in folders}
    for key in sorted(mapping, key=len, reverse=True):
        if rel == key or rel.startswith(key + os.sep):
            rest = rel[len(key):].lstrip(os.sep)
            return os.path.join(mapping[key], rest) if rest else mapping[key]
    raise ValueError(rel)


def _via_symlink(dest):
    """True if dest is under HOME and any part of its path below HOME is a symlink."""
    try:
        parts = Path(dest).relative_to(HOME).parts
    except ValueError:
        return False
    cur = HOME
    for part in parts:
        cur = cur / part
        if cur.is_symlink():
            return True
    return False


def destinations(snapshot, paths, folders=None):
    """Where restore() would write: [(destination, True if it is in a folder chosen for backup now)]. A path restore()
    would refuse is left out."""
    snapshot = os.path.realpath(snapshot)
    folders = folders if folders is not None else config()["folders"]
    sources = _sources(snapshot)
    found = []
    for p in paths:
        src = os.path.realpath(p)
        keys = sources if sources is not None else [_key(f) for f in folders]
        for item in [os.path.join(snapshot, k) for k in keys] if src == snapshot else [src]:
            try:
                dest = _origin(os.path.relpath(item, snapshot), folders, sources)
            except ValueError:
                continue
            if os.path.exists(item):
                found.append((dest, any(_within(dest, f) for f in folders)))
    return found


def restore(snapshot, paths, folders=None):
    """Copy files or folders from a snapshot back to where they came from. Files that would be
    overwritten are kept beside them as NAME.before-restore-DATE-TIME. Returns [(path, ok, message)]."""
    snapshot = os.path.realpath(snapshot)
    folders = folders if folders is not None else config()["folders"]
    sources = _sources(snapshot)
    suffix = ".before-restore-" + time.strftime("%Y%m%d-%H%M%S")   # a new name each time, so an older copy survives
    results = []
    for p in paths:
        src = os.path.realpath(p)
        if src == snapshot:                                  # the whole snapshot: each backed-up folder in it
            keys = sources if sources is not None else {_key(f): f for f in folders}
            inside = [os.path.join(snapshot, key) for key in keys]
            results += restore(snapshot, [d for d in inside if os.path.exists(d)], folders)
            continue
        if not src.startswith(snapshot + os.sep):
            results.append((p, False, _("not inside this snapshot")))
            continue
        try:
            dest = _origin(os.path.relpath(src, snapshot), folders, sources)
        except ValueError:
            results.append((p, False, _("This backup doesn't record where that came from, so nothing was written")))
            continue
        if _via_symlink(dest):
            results.append((dest, False, _("the path goes through a symlink, so nothing was written")))
            continue
        os.makedirs(os.path.dirname(dest), exist_ok=True)
        # --no-links: a symlink on the snapshot media is skipped, never recreated under HOME
        args = ["rsync", "-a", "--no-links", "--backup", "--suffix=" + suffix]
        args += [src + "/", dest + "/"] if os.path.isdir(src) else [src, dest]
        rc, o = run(args, timeout=3600)
        results.append((dest, rc == 0, o.strip()[-200:]))
    return results


def last_backup():
    from . import maintenance
    try:
        return json.loads((maintenance.STATE / "last-backup.json").read_text())
    except (OSError, ValueError):
        return None


RESTIC_PASSWORD = Path(GLib.get_user_config_dir()) / "mintcare" / "restic-password"


def restic_ready():
    return has_cmd("restic")


def _restic(args, repo, password_file=None, timeout=600):
    """Run restic on `repo`. The arguments are a list, so nothing in them is read by a shell."""
    if not repo or repo.startswith("-"):
        return 2, _("Choose a folder or repository first")
    # The repository goes in the environment: a command line can be read by every user on the PC.
    return run(["restic", *args, "--password-file", str(password_file or RESTIC_PASSWORD)],
               timeout=timeout, env_extra={"RESTIC_REPOSITORY": repo})


def restic_init(repo, password):
    """Create the encrypted repository. The password is kept only once restic has accepted it."""
    if not password:
        return False, _("Type a password first")
    RESTIC_PASSWORD.parent.mkdir(parents=True, exist_ok=True)
    tmp = RESTIC_PASSWORD.with_name(RESTIC_PASSWORD.name + ".new")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(password)
    rc, text = _restic(["init"], repo, tmp, timeout=120)
    if rc == 0:
        os.replace(tmp, RESTIC_PASSWORD)
    else:
        tmp.unlink(missing_ok=True)
    lines = text.strip().splitlines()
    return rc == 0, lines[-1] if lines else ""


def restic_backup(b=None, timeout=24 * 3600):
    """One encrypted snapshot of the chosen folders. Returns (ok, last line of restic's output)."""
    b = b or config()
    folders = [f for f in b["folders"] if os.path.isdir(f)]
    if not folders:
        return False, _("None of the chosen folders exist")
    args = ["backup"]
    for ex in b.get("excludes", DEFAULT_EXCLUDES):
        args += ["--exclude", ex]
    rc, text = _restic(args + folders, b.get("restic_repo", ""), timeout=timeout)
    lines = text.strip().splitlines()
    return rc == 0, lines[-1] if lines else ""


def restic_latest(b=None):
    """Time of the newest encrypted snapshot, as restic writes it, or None."""
    b = b or config()
    rc, text = _restic(["snapshots", "--json"], b.get("restic_repo", ""), timeout=120)
    try:
        times = [s["time"] for s in json.loads(text) if s.get("time")] if rc == 0 else []
    except (ValueError, TypeError):
        return None
    return max(times) if times else None


CALENDAR = {"daily": "daily", "weekly": "Sun *-*-* 12:00", "monthly": "*-*-01 12:00"}


def install_timer(frequency):
    from . import maintenance
    d = maintenance.UNIT_DIR
    d.mkdir(parents=True, exist_ok=True)
    cmd = shlex.join(maintenance.launcher() + ["backup"])
    (d / SERVICE).write_text(f"# Managed by MintCare\n[Unit]\nDescription=MintCare home folder backup\n\n"
                             f"[Service]\nType=oneshot\nExecStart={cmd}\nNice=15\nIOSchedulingClass=idle\n")
    (d / TIMER).write_text(f"# Managed by MintCare\n[Unit]\nDescription=MintCare home folder backup ({frequency})\n\n"
                           f"[Timer]\nOnCalendar={CALENDAR.get(frequency, CALENDAR['weekly'])}\nPersistent=true\n"
                           "RandomizedDelaySec=20min\n\n[Install]\nWantedBy=timers.target\n")
    run(["systemctl", "--user", "daemon-reload"])
    rc, o = run(["systemctl", "--user", "enable", "--now", TIMER])
    if rc != 0:
        raise RuntimeError(o)


def remove_timer():
    from . import maintenance
    run(["systemctl", "--user", "disable", "--now", TIMER])
    for f in (TIMER, SERVICE):
        (maintenance.UNIT_DIR / f).unlink(missing_ok=True)
    run(["systemctl", "--user", "daemon-reload"])


def timer_next():
    if out(["systemctl", "--user", "is-enabled", TIMER]) != "enabled":
        return None
    return out(["systemctl", "--user", "show", "-p", "NextElapseUSecRealtime", "--value", TIMER])


# ------------------------------------------------------------------ export / import settings

def export_settings(path):
    from . import maintenance, tweaks
    data = {
        "mintcare": __version__,
        "exported": time.strftime("%Y-%m-%d %H:%M"),
        "settings": {k: v for k, v in maintenance.load_settings().items() if k != "backup"},
        "tweaks": [t.id for t in tweaks.TWEAKS if t.available() and t.state() == "mintcare"],
        "startup_disabled": [f for f, i in maintenance._changes()["autostart"].items() if i["was_enabled"]],
    }
    Path(path).write_text(json.dumps(data, indent=2))
    return data


def import_settings(path):
    """Apply saved settings; return the tweak ids to select (they still need Apply on Optimise)."""
    from . import autostart, maintenance, tweaks
    data = json.loads(Path(path).read_text())
    if not isinstance(data, dict) or "mintcare" not in data or not isinstance(data.get("settings", {}), dict):
        raise ValueError(_("This isn't a MintCare settings file"))
    st = maintenance.load_settings()
    report_folder = st.get("maintenance", {}).get("report_folder", "")    # a folder on this computer: never taken from the file
    for k, v in data.get("settings", {}).items():
        if k in st and k != "backup":
            st[k] = v
    if isinstance(st.get("maintenance"), dict):
        st["maintenance"]["report_folder"] = report_folder
    maintenance.save_settings(st)
    for f in data.get("startup_disabled", []):
        if not autostart.is_plain_name(f):
            continue
        try:
            had = (autostart.USER_DIR / f).exists()
            autostart.set_enabled(f, False)
            maintenance.note_autostart(f, False, had)
        except (OSError, FileNotFoundError):
            pass
    return [i for i in data.get("tweaks", []) if i in tweaks.BY_ID and tweaks.BY_ID[i].available()]


def verify(snapshot, sample=300):
    """Read a random sample of files in a snapshot. Returns (files read, unreadable paths).

    Checks that the copies can be read, not that they match the originals: a full comparison would
    read everything again. Each sampled file is read to the end, so a damaged tail is caught.
    shortcut: a damaged file outside the sample is missed; raise `sample` or compare fully.
    """
    import random
    files = [p for p in Path(snapshot).rglob("*") if p.is_file() and not p.is_symlink()]
    picked = random.sample(files, min(sample, len(files)))
    bad = []
    for f in picked:
        try:
            with open(f, "rb") as fh:
                while fh.read(1 << 20):
                    pass
        except OSError:
            bad.append(str(f))
    return len(picked), bad


def compare_with_originals(snapshot, folders, excludes=DEFAULT_EXCLUDES):
    """Compare every file in a snapshot with its original, by checksum. Returns (files checked, paths that differ).

    A file changed since the backup, or deleted from the original since then, counts as different. Every file
    is read twice, so this can take a long time.
    """
    checked, differ = 0, []
    for folder in folders:
        copy = Path(snapshot) / _key(folder)
        if not copy.is_dir():
            differ.append(folder)
            continue
        # --delete makes rsync list files that exist only in the snapshot ("*deleting"); -n changes nothing
        args = ["rsync", "-rcn", "--delete", "--stats", "--out-format=%i %n"] + [f"--exclude={ex}" for ex in excludes]
        rc, text = run(args + [folder.rstrip("/") + "/", str(copy) + "/"], timeout=24 * 3600)
        if rc != 0:                    # an unfinished comparison proves nothing, so it counts as a failure
            differ.append(_("rsync could not finish comparing {0} (exit {1})").format(folder, rc))
            continue
        m = re.search(r"Number of files: ([\d,]+)", text)
        checked += int(m.group(1).replace(",", "")) if m else 0
        differ += [os.path.join(folder, rel) for rel in differing_files(text)]
    return checked, differ


def differing_files(listing):
    """Files rsync's dry run would copy (new, missing or different) or delete (only in the snapshot), from a
    listing made with --out-format='%i %n'. Both kinds put the name at column 12."""
    return [line[12:] for line in listing.splitlines() if line.startswith((">f", "*deleting"))]


def keep_plan(names, daily=7, weekly=4, monthly=12):
    """Snapshot names to keep: the newest copy from each of the last `daily` days, `weekly` weeks and `monthly`
    months that have one. Names look like 2026-11-15_10-30."""
    from datetime import date
    dated = []
    for name in names:
        try:
            dated.append((time.strptime(name, "%Y-%m-%d_%H-%M"), name))
        except ValueError:
            continue
    dated.sort(reverse=True)                  # newest first: the first copy seen in a period is its newest
    keep = set()
    periods = ((daily, lambda d: d), (weekly, lambda d: d.isocalendar()[:2]), (monthly, lambda d: (d.year, d.month)))
    for limit, period in periods:
        seen = set()
        for t, name in dated:
            key = period(date(t.tm_year, t.tm_mon, t.tm_mday))
            if key in seen:
                continue
            if len(seen) == limit:
                break
            seen.add(key)
            keep.add(name)
    return keep
