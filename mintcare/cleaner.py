"""Junk cleaner. scan() runs unprivileged and estimates what each item frees."""

import os
import re
import shlex
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Optional

from .i18n import _, ngettext
from .util import dir_size, has_cmd, out, q, run

HOME = Path.home()


@dataclass
class CleanItem:
    id: str
    title: str
    description: str
    scan: Callable[[], tuple]           # -> (bytes or None, detail)
    root_script: Optional[str] = None
    user_script: Optional[str] = None
    default: bool = True
    available: Callable[[], bool] = lambda: True


def _files_size(paths):
    total = 0
    for p in paths:
        try:
            total += p.lstat().st_blocks * 512
        except OSError:
            pass
    return total


def s_apt():
    debs = list(Path("/var/cache/apt/archives").glob("*.deb"))
    return _files_size(debs), ngettext("{0} downloaded package file", "{0} downloaded package files", len(debs)).format(len(debs))


def _autoremove_pkgs():
    o = out(["apt-get", "-s", "-o", "Debug::NoLocking=1", "autoremove", "--purge"], timeout=60)
    return [l.split()[1] for l in o.splitlines() if l.startswith("Purg ") or l.startswith("Remv ")]


def s_autoremove():
    pkgs = _autoremove_pkgs()
    if not pkgs:
        return 0, _("Nothing to remove")
    o = out(["dpkg-query", "-W", "-f=${Installed-Size}\n"] + pkgs)
    kb = sum(int(x) for x in o.split() if x.isdigit())
    kernels = sum(1 for p in pkgs if p.startswith("linux-image-"))
    detail = ngettext("{0} package", "{0} packages", len(pkgs)).format(len(pkgs))
    if kernels:
        detail += ngettext(", including {0} old kernel", ", including {0} old kernels", kernels).format(kernels)
    return kb * 1024, detail


def s_residual():
    pkgs = out("dpkg -l | awk '/^rc/{print $2}'").split()
    return None, ngettext("{0} removed package with leftover config", "{0} removed packages with leftover config",
                          len(pkgs)).format(len(pkgs))


def s_journal():
    o = out(["journalctl", "--disk-usage"])
    return None, o.replace("Archived and active journals take up ", "Journal uses ").rstrip(".") or "Unknown"


LOG_PATTERNS = ("*.gz", "*.[0-9]", "*.old", "*.xz")


def _old_logs():
    found = []
    for pat in LOG_PATTERNS:
        found += [p for p in Path("/var/log").rglob(pat) if p.is_file()]
    return found


def s_oldlogs():
    try:
        logs = _old_logs()
    except OSError:
        logs = []
    return _files_size(logs), ngettext("{0} rotated log file", "{0} rotated log files", len(logs)).format(len(logs))


def s_crash():
    files = [p for p in Path("/var/crash").glob("*") if p.is_file()]
    return _files_size(files), ngettext("{0} crash report", "{0} crash reports", len(files)).format(len(files))


def s_thumbs():
    return dir_size(HOME / ".cache/thumbnails"), _("Preview images regenerated on demand")


# Developer and AI model caches under ~/.cache. The stale sweep leaves them alone: they are big and slow to
# download again, and their own items (Developer caches, AI model downloads) clean them when you choose.
KEPT_CACHES = ("pip", "yarn", "go-build", "huggingface")


def _stale_cache_files(days=30, cache=HOME / ".cache"):
    cutoff = time.time() - days * 86400
    kept = {str(cache / name) for name in KEPT_CACHES}
    total = n = 0
    for dirpath, dirs, files in os.walk(cache, onerror=lambda e: None):
        dirs[:] = [d for d in dirs if os.path.join(dirpath, d) not in kept]
        for f in files:
            try:
                st = os.lstat(os.path.join(dirpath, f))
            except OSError:
                continue
            if max(st.st_atime, st.st_mtime) < cutoff:
                total += st.st_blocks * 512
                n += 1
    return total, n


CACHE_DAYS = 30                     # the default; the Clean page can change it (setting cache_days)
CACHE_MIN_DAYS = 7                  # shortcut: shorter ages delete caches apps still use, upgrade after checking apps


def cache_days():
    """How many days a cache file must go untouched before the cache clean removes it."""
    from . import maintenance           # imported here, as maintenance imports this module
    try:
        days = int(maintenance.load_settings().get("cache_days", CACHE_DAYS))
    except (TypeError, ValueError):
        return CACHE_DAYS
    return min(max(days, CACHE_MIN_DAYS), 3650)


def s_usercache():
    days = cache_days()
    size, n = _stale_cache_files(days)
    return size, _('{0:,} files in ~/.cache unused for {1}+ days').format(n, days), usercache_script(days=days)


def usercache_script(cache=HOME / ".cache", days=CACHE_DAYS):
    """Delete files under ~/.cache untouched for `days` days, then the folders left empty. KEPT_CACHES are never touched."""
    keep = " ".join(f"! -path {q(str(cache / name) + '/*')} ! -path {q(str(cache / name))}" for name in KEPT_CACHES)
    return (f"find {q(cache)} -type f -atime +{int(days)} -mtime +{int(days)} {keep} -delete; "
            f"find {q(cache)} -mindepth 1 -type d -empty {keep} -delete")


def current_user_script(item):
    """The user-level script to run now: the cache clean uses the age set on the Clean page."""
    return usercache_script(days=cache_days()) if item.id == "usercache" else item.user_script


DEV_CACHES = [HOME / ".cache/pip", HOME / ".npm/_cacache", HOME / ".cache/yarn",
              HOME / ".cache/go-build", HOME / ".cargo/registry/cache"]


def s_devcache():
    present = [p for p in DEV_CACHES if p.exists()]
    names = ", ".join(p.relative_to(HOME).as_posix() for p in present) or _("none found")
    return sum(dir_size(p) for p in present), names


def s_docker():
    """Docker's own summary of what it could reclaim. None for the size: docker reports it in words."""
    rc, o = run(["docker", "system", "df", "--format", "{{.Type}}: {{.Reclaimable}}"], timeout=30)
    if rc != 0 or not o.strip():
        return None, _("Docker isn't reachable from your account")
    return None, "; ".join(line.strip() for line in o.splitlines() if line.strip())


AI_MODELS = [HOME / ".cache/huggingface/hub", HOME / ".ollama/models"]


def s_aimodels():
    present = [p for p in AI_MODELS if p.exists()]
    names = ", ".join(p.as_posix().replace(str(HOME), "~") for p in present) or _("none found")
    return sum(dir_size(p) for p in present), names


def s_trash():
    t = HOME / ".local/share/Trash"
    n = len(list((t / "files").glob("*"))) if (t / "files").exists() else 0
    return dir_size(t), ngettext("{0} item in the Trash", "{0} items in the Trash", n).format(n)


def s_flatpak():
    o = out(["flatpak", "list", "--runtime", "--columns=application"])
    n = len(o.splitlines())
    return None, ngettext("{0} runtime installed; unused ones are removed", "{0} runtimes installed; unused ones are removed",
                    n).format(n)


SPICES = HOME / ".local/share/cinnamon"
SPICE_KEYS = ("enabled-applets", "enabled-desklets", "enabled-extensions")


def unused_spices(enabled=None):
    """Applets, desklets and extensions you downloaded but aren't using (never the built-in ones)."""
    if enabled is None:
        enabled = " ".join(out(["gsettings", "get", "org.cinnamon", k]) for k in SPICE_KEYS)
    if not enabled.strip():
        return []                           # couldn't read what's in use: report nothing rather than guess
    return [d for kind in ("applets", "desklets", "extensions") for d in sorted((SPICES / kind).glob("*"))
            if d.is_dir() and d.name not in enabled]


def s_spices():
    found = unused_spices()
    return sum(dir_size(d) for d in found), (", ".join(d.name for d in found[:4]) or _("none found"))


SPICES_SCRIPT = (
    "en=\"$(for k in " + " ".join(SPICE_KEYS) + "; do gsettings get org.cinnamon $k; done)\"\n"
    "[ -n \"$en\" ] || { echo 'Could not read the enabled add-ons; nothing removed'; exit 0; }\n"
    f"for d in {q(str(SPICES))}/applets/*/ {q(str(SPICES))}/desklets/*/ {q(str(SPICES))}/extensions/*/; do\n"
    "  [ -d \"$d\" ] || continue; u=\"$(basename \"$d\")\"\n"
    "  case \"$en\" in *\"$u\"*) ;; *) gio trash \"$d\" && echo \"Moved $u to the Trash\";; esac\n"
    "done")


VAR_APP = HOME / ".var/app"


def leftover_flatpak_data(installed=None):
    """~/.var/app folders of Flatpak apps that are no longer installed."""
    if installed is None:
        installed = out(["flatpak", "list", "--app", "--columns=application"]).split()
    if not installed:
        return []                           # flatpak list failed or nothing installed: don't guess
    return [d for d in sorted(VAR_APP.glob("*")) if d.is_dir() and d.name not in installed]


def s_flatpakdata():
    found = leftover_flatpak_data()
    return sum(dir_size(d) for d in found), (", ".join(d.name for d in found[:3]) or _("none found"))


FLATPAKDATA_SCRIPT = (
    "inst=\"$(flatpak list --app --columns=application)\"\n"
    "[ -n \"$inst\" ] || { echo 'Could not list installed Flatpaks; nothing removed'; exit 0; }\n"
    f"for d in {q(str(VAR_APP))}/*/; do\n"
    "  [ -d \"$d\" ] || continue; a=\"$(basename \"$d\")\"\n"
    "  printf '%s\\n' \"$inst\" | grep -qxF \"$a\" || { gio trash \"$d\" && echo \"Moved $a data to the Trash\"; }\n"
    "done")


# Browser caches: (id, name, cache dirs relative to HOME, process names)
BROWSERS = [
    ("firefox", "Firefox", [".cache/mozilla/firefox", ".var/app/org.mozilla.firefox/cache/mozilla"],
     ["firefox", "firefox-bin"]),
    ("brave", "Brave", [".cache/BraveSoftware", ".var/app/com.brave.Browser/cache"], ["brave"]),
    ("chrome", "Google Chrome", [".cache/google-chrome", ".var/app/com.google.Chrome/cache"], ["chrome"]),
    ("chromium", "Chromium", [".cache/chromium", ".var/app/org.chromium.Chromium/cache"], ["chromium"]),
    ("vivaldi", "Vivaldi", [".cache/vivaldi"], ["vivaldi-bin"]),
    ("edge", "Microsoft Edge", [".cache/microsoft-edge"], ["msedge"]),
    ("opera", "Opera", [".cache/opera"], ["opera"]),
    ("librewolf", "LibreWolf", [".cache/librewolf", ".var/app/io.gitlab.librewolf-community/cache"],
     ["librewolf"]),
]


def running(procs):
    names = set()
    for comm in Path("/proc").glob("[0-9]*/comm"):
        try:
            names.add(comm.read_text().strip())
        except OSError:
            pass
    return any(p in names or any(n.startswith(p) for n in names) for p in procs)


def browser_of(item_id):
    """The BROWSERS entry (id, name, dirs, procs) behind a browser-<id> clean item, or None."""
    return next((b for b in BROWSERS if item_id == f"browser-{b[0]}"), None)


def close_browser_script(procs):
    """Ask the browser to quit as the user, then give it time to finish. Only run after the user agrees."""
    return "; ".join(f"pkill -TERM -x -u \"$(id -u)\" {q(p)}" for p in procs) + "; sleep 3"


def _browser_scan(dirs, procs, name):
    def scan():
        present = [HOME / d for d in dirs if (HOME / d).exists()]
        size = sum(dir_size(p) for p in present)
        if running(procs):
            return size, _('{0} is open — close it first or this item is skipped').format(name)
        return size, _('Cached pages and images; {0} rebuilds them as you browse').format(name)
    return scan


def _browser_script(dirs, procs, name):
    paths = " ".join(q(str(HOME / d)) for d in dirs)
    pat = "|".join(procs)
    return (f"if pgrep -x -u \"$(id -u)\" '({pat})' >/dev/null; then echo 'Skipped: {name} is running'; "
            f"else for d in {paths}; do [ -d \"$d\" ] && find \"$d\" -mindepth 1 -delete; done; "
            f"echo 'Cleared {name} cache'; fi")


def _browser_items():
    items = []
    for bid, name, dirs, procs in BROWSERS:
        if not any((HOME / d).exists() for d in dirs):
            continue
        items.append(CleanItem(f"browser-{bid}", f"{name} cache", _("{0}'s disk cache.").format(name),
                               _browser_scan(dirs, procs, name),
                               user_script=_browser_script(dirs, procs, name)))
    return items


STALE_DAYS = 90
STALE_ROOT = HOME                # where project folders are looked for
STALE_DEPTH = 6                  # how many folders deep to look
STALE_FILE_CAP = 50000           # bigger projects are left alone rather than walked
STALE_SKIP = {".cache", ".local", ".var", ".npm", ".cargo", ".rustup", ".gradle", ".m2", "snap"}
STALE_NAMES = {"node_modules": "package.json", "target": "Cargo.toml", "venv": None, ".venv": None}


def _is_project_folder(path, name, top):
    """A dependency or build folder counts only beside its project's file (a Python venv holds its own)."""
    if STALE_NAMES[name] is None:
        return os.path.isfile(os.path.join(path, "pyvenv.cfg"))
    return os.path.isfile(os.path.join(top, STALE_NAMES[name]))


def _newest_change(project, skip):
    """Newest file time under `project`, leaving out the folder `skip`. None when there are too many files to judge."""
    newest, seen = 0.0, 0
    for top, dirs, files in os.walk(project):
        dirs[:] = [d for d in dirs if os.path.join(top, d) != skip]
        for name in files:
            seen += 1
            if seen > STALE_FILE_CAP:
                return None
            try:
                newest = max(newest, os.lstat(os.path.join(top, name)).st_mtime)
            except OSError:
                pass
    return newest


def stale_folders(root=None, days=STALE_DAYS, skip=()):
    """[(path, bytes)] for dependency and build folders whose project has had no file change for `days` days.
    Projects at or under a `skip` folder are left out."""
    root = str(root or STALE_ROOT)
    cutoff = time.time() - days * 86400
    found = []
    for top, dirs, _files in os.walk(root):
        depth = top[len(root):].count(os.sep)
        kept = []
        for d in dirs:
            path = os.path.join(top, d)
            if d in STALE_NAMES:                       # checked here and never walked into
                newest = (_newest_change(top, path) if top != root and _is_project_folder(path, d, top)
                          and not _under(top, skip) else None)
                if newest is not None and newest < cutoff:
                    found.append((path, dir_size(path)))
            elif d not in STALE_SKIP and not d.startswith(".Trash") and depth < STALE_DEPTH:
                kept.append(d)
        dirs[:] = kept
    return found


def stale_skip():
    """Folders the user has told the unused-project scan to leave alone (set on the Clean page)."""
    from . import maintenance           # imported here, as maintenance imports this module
    return [os.path.normpath(str(p)) for p in maintenance.load_settings().get("stale_skip", []) if str(p).strip()]


def _under(path, roots):
    return any(path == r or path.startswith(r + os.sep) for r in roots)


def s_stale():
    found = stale_folders(skip=stale_skip())
    script = "\n".join(f"gio trash {q(p)}" for p, _n in found) or None   # what Clean runs for exactly these folders
    if not found:
        return 0, _("none found"), script
    names = ", ".join(os.path.relpath(p, HOME) for p, _n in found[:3])
    return sum(n for _p, n in found), ngettext("{0} folder, for example {1}", "{0} folders, for example {1}",
                                               len(found)).format(len(found), names), script


RECENT_FILE = HOME / ".local/share/recently-used.xbel"


def s_recent():
    if not RECENT_FILE.is_file():
        return 0, _("none found")
    n = RECENT_FILE.read_text(errors="ignore").count("<bookmark ")
    return RECENT_FILE.stat().st_size, ngettext("{0} recently opened file", "{0} recently opened files", n).format(n)


BROKEN_DEPTH = 3                                  # how far below your home folder to look for dead links
LAUNCHER_DIRS = [HOME / ".local/share/applications", HOME / ".config/autostart"]


def desktop_missing(text):
    """True when a launcher starts a program that isn't installed (TryExec, else the first program in Exec)."""
    lines = text.splitlines()
    prog = next((ln[8:].strip() for ln in lines if ln.startswith("TryExec=")), "")
    if not prog:
        exe = next((ln[5:] for ln in lines if ln.startswith("Exec=")), "")
        try:
            words = [w for w in shlex.split(exe) if w != "env" and "=" not in w]
        except ValueError:
            return False
        prog = words[0] if words else ""
    if not prog:
        return False
    return not (os.path.exists(prog) if prog.startswith("/") else shutil.which(prog))


def broken_links(root=HOME, depth=BROKEN_DEPTH):
    """Symlinks under root whose target is gone. Hidden folders are skipped; the search stops `depth` levels down."""
    found = []

    def walk(folder, level):
        try:
            entries = list(os.scandir(folder))
        except OSError:
            return
        for e in entries:
            if e.is_symlink() and not os.path.exists(e.path):
                found.append(e.path)
            elif level < depth and e.is_dir(follow_symlinks=False) and not e.name.startswith("."):
                walk(e.path, level + 1)
    walk(str(root), 1)
    return found


def broken_launchers(dirs=LAUNCHER_DIRS):
    """Launcher files (.desktop) whose program has been uninstalled."""
    found = []
    for folder in dirs:
        if not Path(folder).is_dir():
            continue
        for p in sorted(Path(folder).glob("*.desktop")):
            try:
                if desktop_missing(p.read_text(errors="ignore")):
                    found.append(str(p))
            except OSError:
                pass
    return found


def s_broken():
    found = broken_links() + broken_launchers()
    script = "\n".join(f"gio trash {q(p)}" for p in found) or None   # what Clean runs for exactly these links
    if not found:
        return 0, _("none found"), script
    names = ", ".join(os.path.relpath(p, HOME) if p.startswith(str(HOME) + os.sep) else p for p in found[:3])
    return None, ngettext("{0} broken link or launcher, for example {1}", "{0} broken links or launchers, for example {1}",
                          len(found)).format(len(found), names), script


# ------------------------------------------------------------------ data left by removed apt apps

SHARED_DIRS = {"autostart", "dconf", "systemd", "fontconfig", "fonts", "icons", "themes", "applications", "Trash",
               "mintcare"}
LEFTOVER_BASES = [HOME / ".config", HOME / ".local/share", HOME / ".cache"]


def _norm(name):
    return re.sub(r"[^a-z0-9]", "", name.lower())


def leftover_dirs(removed, installed, bases=None):
    """Folders in ~/.config, ~/.local/share and ~/.cache named after a removed package, unless an installed
    package has the same name too."""
    gone = {_norm(p) for p in removed} - {_norm(p) for p in installed}
    found = []
    for base in bases or LEFTOVER_BASES:
        try:
            entries = list(os.scandir(base))
        except OSError:
            continue
        for e in entries:
            if e.name.startswith(".") or e.name in SHARED_DIRS or not e.is_dir(follow_symlinks=False):
                continue
            if _norm(e.name) in gone:
                found.append(e.path)
    return sorted(found)


def apt_leftovers(names, pk, bases=None):
    """[(path, bytes)] of home folders named after packages the user asked apt to remove. Only the packages
    the user picked count, not the dependencies apt adds, so a library's folder is never offered. pk is
    packages.installed()."""
    still = [p for p in pk if p not in names]
    return [(p, dir_size(p)) for p in leftover_dirs(names, still, bases)]


def flatpak_data(app_id, base=None):
    """(path, bytes) of a Flatpak app's data folder in ~/.var/app, or None when it has none."""
    d = (base or VAR_APP) / app_id
    return (str(d), dir_size(d)) if d.is_dir() else None


def trash_step(sid, title, paths):
    """A user step that moves these folders to the Trash, where they can still be restored. None when there are
    none."""
    if not paths:
        return None
    return (sid, title, "\n".join(f"gio trash {q(str(p))}" for p in paths))


def s_leftovers():
    from . import packages
    gone = {p["pkg"] for e in packages.history() for p in e["remove"] + e["purge"]}
    found = leftover_dirs(gone, packages.installed())
    script = "\n".join(f"gio trash {q(p)}" for p in found) or None   # what Clean runs for exactly these folders
    if not found:
        return 0, _("none found"), script
    names = ", ".join(os.path.relpath(p, HOME) for p in found[:3])
    return sum(dir_size(p) for p in found), ngettext("{0} folder from a removed app, for example {1}",
                                                     "{0} folders from removed apps, for example {1}",
                                                     len(found)).format(len(found), names), script


def measure(item):
    """(bytes or None, detail, script): the script is what Clean runs for what this scan found. Most scans return
    two values and use the item's own script; the three that find files also return the script they built."""
    found = item.scan()
    if len(found) == 3:
        return found
    return found[0], found[1], item.user_script


ITEMS = [
    CleanItem("apt", _("Package download cache"), _("Downloaded .deb files that are already installed."),
              s_apt, root_script="apt-get clean"),
    CleanItem("autoremove", _("Old kernels & orphaned packages"),
              _("Dependencies no longer needed and kernels older than the current fallback."),
              s_autoremove, root_script="DEBIAN_FRONTEND=noninteractive apt-get autoremove --purge -y", default=False),
    CleanItem("residual", _("Leftover package configs"), _("Config files of packages you already removed."),
              s_residual, root_script="dpkg -l | awk '/^rc/{print $2}' | xargs -r dpkg --purge", default=False),
    CleanItem("journal", _("System journal older than 7 days"), _("Old systemd log entries."),
              s_journal, root_script="journalctl --vacuum-time=7d", default=False),
    CleanItem("oldlogs", _("Rotated log files"), _("Compressed and rotated logs in /var/log."),
              s_oldlogs,
              root_script="find /var/log -type f \\( " +
                          " -o ".join(f"-name {q(p)}" for p in LOG_PATTERNS) + " \\) -delete", default=False),
    CleanItem("crash", _("Crash reports"), _("Saved crash dumps in /var/crash."),
              s_crash, root_script="rm -f /var/crash/*"),
    CleanItem("flatpak", _("Unused Flatpak runtimes"), _("Runtimes left behind after apps were removed."),
              s_flatpak,
              root_script="flatpak uninstall --system --unused -y --noninteractive || true",
              user_script="flatpak uninstall --user --unused -y --noninteractive || true",
              available=lambda: has_cmd("flatpak")),
    CleanItem("thumbs", _("Thumbnail cache"), _("Cached file previews."), s_thumbs,
              user_script=f"rm -rf {q(HOME / '.cache/thumbnails')}/*"),
    CleanItem("recent", _("Recent files list"),
              _("The list of recently opened files that the file manager and apps show. Your files aren't touched."),
              s_recent, user_script=f"rm -f {q(RECENT_FILE)}", default=False),
    CleanItem("usercache", _("Stale application cache"),
              _("Cache files no app has touched for the number of days set on this page."),
              s_usercache, user_script=usercache_script()),
    *_browser_items(),
    CleanItem("flatpakdata", _("Data of removed Flatpak apps"),
              _("Settings and files that uninstalled Flatpak apps left in ~/.var/app. Moved to the Trash."),
              s_flatpakdata, user_script=FLATPAKDATA_SCRIPT, default=False,
              available=lambda: has_cmd("flatpak") and VAR_APP.is_dir()),
    CleanItem("spices", _("Unused Cinnamon add-ons"),
              _("Applets, desklets and extensions you downloaded but don't use. Moved to the Trash."),
              s_spices, user_script=SPICES_SCRIPT, default=False,
              available=lambda: SPICES.is_dir() and has_cmd("gsettings")),
    CleanItem("devcache", _("Developer caches"), _("pip, npm, yarn, Go and Cargo download caches."),
              s_devcache, default=False,
              user_script="\n".join(f"rm -rf {q(p)}" for p in DEV_CACHES)),
    CleanItem("docker", _("Unused Docker images and build cache"),
              _("Dangling images and the build cache. Containers, volumes and images in use are kept."),
              s_docker, root_script="docker image prune -f\ndocker builder prune -f", default=False,
              available=lambda: has_cmd("docker")),
    CleanItem("aimodels", _("AI model downloads"),
              _("Hugging Face and Ollama models in your account. They download again when you need them. "
                "Moved to the Trash; empty the Trash to free the space."),
              s_aimodels, default=False,
              user_script="\n".join(f"if [ -e {q(p)} ]; then gio trash {q(p)}; fi" for p in AI_MODELS),
              available=lambda: any(p.exists() for p in AI_MODELS)),
    CleanItem("stale", _("Unused project folders"),
              _("Dependency and build folders (node_modules, Rust target, Python venvs) of projects with no changed "
                "files for {0} days. Moved to the Trash; your code is kept.").format(STALE_DAYS),
              s_stale, default=False),
    CleanItem("broken", _("Broken links and launchers"),
              _("Symbolic links and app launchers whose target is gone, in your home folder. Links to unplugged drives "
                "are listed too. Moved to the Trash."),
              s_broken, default=False),
    CleanItem("leftovers", _("Data of removed apt apps"),
              _("Settings and caches that packages you removed left in ~/.config, ~/.local/share and ~/.cache. "
                "Moved to the Trash."),
              s_leftovers, default=False),
    CleanItem("trash", _("Empty Trash"), _("Permanently deletes everything in your Trash."),
              s_trash, default=False, user_script="gio trash --empty"),
]

BY_ID = {i.id: i for i in ITEMS}
