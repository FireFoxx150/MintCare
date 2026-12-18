"""Scheduled check-ups, safety-snapshot preference, change tracking for "Undo all", and history.

Everything here is per-user: settings in ~/.config/mintcare, history and change records in
~/.local/state/mintcare, and the schedule is a systemd *user* timer (no root needed).
"""

import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

from gi.repository import GLib

from .i18n import _
from . import STATE_DIR
from .util import human, out, run

CONFIG_DIR = Path(GLib.get_user_config_dir()) / "mintcare"
STATE = Path(os.environ.get("XDG_STATE_HOME") or Path.home() / ".local" / "state") / "mintcare"
SETTINGS_FILE = CONFIG_DIR / "settings.json"
HISTORY_FILE = STATE / "history.jsonl"
CHANGES_FILE = STATE / "changes.json"
LAST_RUN_FILE = STATE / "last-maintenance.json"
UNIT_MARKERS = Path(STATE_DIR) / "units"
UNIT_DIR = Path(GLib.get_user_config_dir()) / "systemd" / "user"
TIMER = "mintcare-maintenance.timer"
SERVICE = "mintcare-maintenance.service"
SAFE_CLEAN = ["thumbs", "usercache", "browser"]          # user-level items allowed unattended
HISTORY_MAX = 3000

DEFAULTS = {
    "theme": "dark",                     # system | dark | light | contrast
    "level": "intermediate",             # beginner | intermediate | advanced
    "tray": False, "tray_autostart": False,
    "check_updates": True,               # ask GitHub (at most every 6 h) whether a newer MintCare exists
    "snapshot_before": "ask",            # ask | always | never
    "cache_days": 30,                    # the cache clean removes files untouched this long
    "stale_skip": [],                    # folders the unused-project scan leaves alone
    "maintenance": {"frequency": "weekly", "clean": ["thumbs", "usercache"], "notify": "issues",
                    "report": False, "report_format": "pdf", "report_folder": ""},
}


# ------------------------------------------------------------------ settings

def load_settings():
    s = json.loads(json.dumps(DEFAULTS))
    try:
        if SETTINGS_FILE.stat().st_mode & 0o077:     # a file written before this check may be readable by others
            os.chmod(SETTINGS_FILE, 0o600)           # it can hold a restic repository URL with credentials
        user = json.loads(SETTINGS_FILE.read_text())
        if not isinstance(user, dict):                # a hand-edited or imported file that is not an object
            return s
        s.update({k: v for k, v in user.items() if k != "maintenance"})
        if isinstance(user.get("maintenance"), dict):  # null, a number or a flag here must not crash the app
            s["maintenance"].update(user["maintenance"])
    except (OSError, ValueError):
        pass
    return s


def save_settings(s):
    CONFIG_DIR.mkdir(parents=True, exist_ok=True)
    tmp = SETTINGS_FILE.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)   # it can hold a repository URL with credentials
    os.fchmod(fd, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(s, indent=2))
    tmp.replace(SETTINGS_FILE)


# ------------------------------------------------------------------ history

KIND_FOR_HEADING = {
    "Repair": "fix", "Optimise": "tweak", "Clean": "clean", "Boot services": "service",
    "Flatpak": "flatpak", "Flatpak update": "flatpak", "Flatpak repair": "flatpak",
    "Timeshift": "snapshot", "Undo": "undo", "Snapshot": "snapshot",
    "Update": "update", "Firmware": "firmware", "Sources": "sources",
}


def record(kind, title, ok=True, detail="", admin=False):
    try:
        STATE.mkdir(parents=True, exist_ok=True)
        fd = os.open(HISTORY_FILE, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        os.fchmod(fd, 0o600)                      # the history names files and apps, so keep it private
        with os.fdopen(fd, "a") as f:
            f.write(json.dumps({"ts": time.time(), "kind": kind, "title": title, "ok": ok,
                                "detail": detail, "admin": admin}) + "\n")
        _trim()
    except OSError:
        pass


def _trim():
    try:
        if HISTORY_FILE.stat().st_size < 600_000:
            return
        lines = HISTORY_FILE.read_text().splitlines()[-HISTORY_MAX:]
        HISTORY_FILE.write_text("\n".join(lines) + "\n")
    except OSError:
        pass


def history(limit=400):
    try:
        lines = HISTORY_FILE.read_text().splitlines()
    except OSError:
        return []
    events = []
    for line in reversed(lines[-limit * 2:]):
        try:
            events.append(json.loads(line))
        except ValueError:
            continue
        if len(events) >= limit:
            break
    return events


def filter_history(events, mode):
    """Keep the events for one Activity log filter: 'changes' (succeeded), 'admin' (run as root), 'errors'."""
    if mode == "changes":
        return [e for e in events if e.get("ok", True)]
    if mode == "admin":
        return [e for e in events if e.get("admin")]
    if mode == "errors":
        return [e for e in events if not e.get("ok", True)]
    return list(events)


def clear_history():
    try:
        HISTORY_FILE.unlink()
    except OSError:
        pass


# ------------------------------------------------------------------ health trend

SCORES_FILE = STATE / "scores.jsonl"


def record_score(score, counts):
    """Append a health-score point; points closer than 30 minutes replace the previous one."""
    point = {"ts": time.time(), "score": score, "fail": counts.get("fail", 0),
             "warn": counts.get("warn", 0), "info": counts.get("info", 0)}
    try:
        STATE.mkdir(parents=True, exist_ok=True)
        lines = SCORES_FILE.read_text().splitlines() if SCORES_FILE.exists() else []
        if lines:
            try:
                if point["ts"] - json.loads(lines[-1])["ts"] < 1800:
                    lines.pop()
            except (ValueError, KeyError):
                pass
        lines.append(json.dumps(point))
        SCORES_FILE.write_text("\n".join(lines[-500:]) + "\n")
    except OSError:
        pass


def scores(limit=60):
    try:
        lines = SCORES_FILE.read_text().splitlines()
    except OSError:
        return []
    out = []
    for line in lines[-limit:]:
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


# ------------------------------------------------------------------ change tracking (for Undo all)

def _changes():
    try:
        c = json.loads(CHANGES_FILE.read_text())
    except (OSError, ValueError):
        c = {}
    c.setdefault("autostart", {})
    c.setdefault("flatpak", [])
    c.setdefault("flatpak_saved", {})
    return c


def _save_changes(c):
    STATE.mkdir(parents=True, exist_ok=True)
    CHANGES_FILE.write_text(json.dumps(c, indent=2))


def note_autostart(file, enabled, had_user_file):
    """Remember the first MintCare change to a startup entry so it can be undone."""
    c = _changes()
    if file not in c["autostart"]:
        c["autostart"][file] = {"was_enabled": not enabled, "created": not had_user_file}
    elif c["autostart"][file]["was_enabled"] == enabled:
        del c["autostart"][file]                 # back where it started: nothing to undo
    _save_changes(c)


def note_flatpak_before(app_id, text):
    """Keep an app's override file as it was before MintCare first changes it, so Undo can put it back."""
    c = _changes()
    if app_id not in c["flatpak"] and app_id not in c["flatpak_saved"]:
        c["flatpak_saved"][app_id] = text
        _save_changes(c)


def note_flatpak(app_id, reset=False):
    c = _changes()
    if reset:
        c["flatpak"] = [a for a in c["flatpak"] if a != app_id]
        c["flatpak_saved"].pop(app_id, None)
    elif app_id not in c["flatpak"]:
        c["flatpak"].append(app_id)
    _save_changes(c)


def undo_inventory():
    """Everything MintCare changed that can be reverted, grouped for the Undo dialog."""
    from . import tweaks
    items = []
    for t in tweaks.TWEAKS:
        if t.revert and t.available() and t.state() == "mintcare":
            items.append(("tweak", t.id, f"Optimisation: {t.title}"))
    if UNIT_MARKERS.is_dir():
        for m in sorted(UNIT_MARKERS.iterdir()):
            items.append(("unit", m.name, _('Re-enable boot service {0}').format(m.name)))
    c = _changes()
    for file, info in c["autostart"].items():
        name = file[:-8] if file.endswith('.desktop') else file
        items.append(("autostart", file, (_('Re-enable startup app {0}') if info["was_enabled"]
                                          else _('Disable startup app {0} again')).format(name)))
    for app in c["flatpak"]:
        items.append(("flatpak", app, _('Reset Flatpak permissions of {0}').format(app)))
    return items


def undo_user_item(kind, key):
    """Undo one per-user change. Root items (tweaks, units) are scripted by the caller."""
    from . import autostart, flatpaks
    c = _changes()
    if kind == "autostart":
        info = c["autostart"].pop(key, None)
        if info and autostart.is_plain_name(key):  # a crafted key is dropped, never used
            user_file = autostart.USER_DIR / key
            if info["created"]:
                user_file.unlink(missing_ok=True)
            else:
                autostart.set_enabled(key, info["was_enabled"])
    elif kind == "flatpak":
        if key in c["flatpak_saved"]:              # put back the file as it was before MintCare's first change
            flatpaks.write_overrides(key, c["flatpak_saved"].pop(key))
        else:                                       # no saved copy (changed before this was recorded): reset
            flatpaks.reset(key)
        c["flatpak"] = [a for a in c["flatpak"] if a != key]
    _save_changes(c)


# ------------------------------------------------------------------ safety snapshots

BY_UUID = Path("/dev/disk/by-uuid")      # a drive that is plugged in has its UUID link here


MIN_FREE_SNAPSHOT = 5 << 30     # shortcut: fixed 5 GB floor, upgrade to size from the last snapshot's change


def timeshift_ready():
    from . import space
    if not shutil.which("timeshift"):
        return False, _("Timeshift is not installed.")
    cfg = space._ts_config()
    uuid = cfg.get("backup_device_uuid")
    if not uuid:
        return False, _("Timeshift has no backup drive set up yet.")
    if not (BY_UUID / uuid).exists():
        return False, _("The Timeshift backup drive isn't connected.")
    free = space.timeshift_free()
    if free is not None and free < MIN_FREE_SNAPSHOT:
        return False, _("Only {0} free on the Timeshift backup drive. A snapshot needs at least {1}. Free up space first.").format(human(free), human(MIN_FREE_SNAPSHOT))
    return True, ""


def recent_snapshot(minutes=30):
    from . import space
    snaps, _note = space.snapshots()
    return bool(snaps) and time.time() - snaps[0]["created"] < minutes * 60


def snapshot_step(reason):
    from .util import q
    comment = f"MintCare: before {reason}"[:60]
    return ("snapshot", _('Timeshift snapshot ({0})').format(comment),
            f"timeshift --create --comments {q(comment)} --tags O --scripted")


# ------------------------------------------------------------------ scheduled check-up

def launcher():
    """Command that starts MintCare (installed package or this source checkout)."""
    if Path("/usr/bin/mintcare").exists() and Path(__file__).resolve().is_relative_to("/usr/lib/mintcare"):
        return ["/usr/bin/mintcare"]
    return [sys.executable, str(Path(__file__).resolve().parent.parent / "mintcare.py")]


def relaunch_command():
    """Start MintCare again a second later, so this process has time to quit. The arguments reach the shell only as "$@"."""
    return ["bash", "-c", 'sleep 1; exec "$@"', "mintcare", *launcher()]


CALENDAR = {"daily": "daily", "weekly": "Mon *-*-* 10:00", "monthly": "*-*-01 10:00"}


def install_timer(frequency):
    UNIT_DIR.mkdir(parents=True, exist_ok=True)
    cmd = shlex.join(launcher() + ["maintain"])
    (UNIT_DIR / SERVICE).write_text(f"""# Managed by MintCare
[Unit]
Description=MintCare scheduled check-up

[Service]
Type=oneshot
ExecStart={cmd}
Nice=10
IOSchedulingClass=idle
""")
    (UNIT_DIR / TIMER).write_text(f"""# Managed by MintCare
[Unit]
Description=MintCare scheduled check-up ({frequency})

[Timer]
OnCalendar={CALENDAR.get(frequency, CALENDAR['weekly'])}
Persistent=true
RandomizedDelaySec=15min

[Install]
WantedBy=timers.target
""")
    run(["systemctl", "--user", "daemon-reload"])
    rc, o = run(["systemctl", "--user", "enable", "--now", TIMER])
    if rc != 0:
        raise RuntimeError(o)


def remove_timer():
    run(["systemctl", "--user", "disable", "--now", TIMER])
    for f in (TIMER, SERVICE):
        (UNIT_DIR / f).unlink(missing_ok=True)
    run(["systemctl", "--user", "daemon-reload"])


def timer_status():
    enabled = out(["systemctl", "--user", "is-enabled", TIMER]) == "enabled"
    nxt = ""
    if enabled:
        nxt = out(["systemctl", "--user", "show", "-p", "NextElapseUSecRealtime", "--value", TIMER])
    return {"enabled": enabled, "next": nxt}


def last_run():
    try:
        return json.loads(LAST_RUN_FILE.read_text())
    except (OSError, ValueError):
        return None


def run_maintenance(notify=True, on_line=None):
    """Scan, do the unattended-safe cleaning chosen in settings, record and notify."""
    from . import checks, cleaner
    from .runner import run_steps
    log = on_line or (lambda s: None)
    s = load_settings()["maintenance"]
    started = time.time()

    log(_("Running checks…"))
    results = [(c, c.run()) for c in checks.CHECKS]
    issues = [(c.title, r.summary) for c, r in results if r.status in (checks.WARN, checks.FAIL)]
    tips = sum(1 for _c, r in results if r.status == checks.INFO)
    counts = {st: sum(1 for _c, r in results if r.status == st) for st in ("fail", "warn", "info")}
    record_score(max(0, 100 - counts["fail"] * 15 - counts["warn"] * 5), counts)  # tips do not count

    wanted = set(s.get("clean", [])) & set(SAFE_CLEAN)     # settings can name any item; only SAFE_CLEAN runs unattended
    items = [i for i in cleaner.ITEMS if i.user_script and not i.root_script and i.available()
             and (i.id in wanted or ("browser" in wanted and i.id.startswith("browser-")))]
    before = shutil.disk_usage(str(Path.home())).free
    cleaned = []
    if items:
        log("Cleaning: " + ", ".join(i.title for i in items))
        res = run_steps([(i.id, i.title, cleaner.current_user_script(i)) for i in items], root=False, on_line=log)
        cleaned = [i.id for i in items if res.get(i.id) == 0]
    freed = max(0, shutil.disk_usage(str(Path.home())).free - before)

    report = {"ts": started, "issues": issues, "tips": tips, "checks": len(results),
              "cleaned": cleaned, "freed": freed}
    try:
        STATE.mkdir(parents=True, exist_ok=True)
        LAST_RUN_FILE.write_text(json.dumps(report, indent=2))
    except OSError:
        pass
    summary = (f"{len(issues)} issue(s)" if issues else "no issues") + \
              (f", freed {human(freed)}" if freed > 1 << 20 else "")
    if s.get("report"):
        log(_("Saving a health report…"))
        from . import report as report_mod
        try:
            saved = report_mod.save_scheduled(s.get("report_format", "pdf"), s.get("report_folder") or None)
            report["report_path"] = saved
            log(_('Report saved: {0}').format(saved))
        except Exception as e:                       # never let the report break the check-up
            log(_("Couldn't save the report: {0}").format(e))
    record("scheduled", _('Scheduled check-up: {0}').format(summary), True,
           "; ".join(t for t, _s in issues))
    log(f"Check-up finished: {summary}")

    mode = s.get("notify", "issues")
    if notify and shutil.which("notify-send") and (mode == "always" or issues):
        title = "MintCare: " + (_('{0} thing(s) need attention').format(len(issues)) if issues else _("all good"))
        body = "\n".join(f"• {t}" for t, _s in issues[:5]) or _("Your system passed every check.")
        if freed > 1 << 20:
            body += f"\nCleaned up {human(freed)}."
        try:
            p = subprocess.run(["notify-send", "-a", "MintCare", "-i", "mintcare",
                                "-A", "open=Open MintCare", title, body],
                               stdout=subprocess.PIPE, text=True, timeout=600)
            if p.stdout.strip() == "open":
                subprocess.Popen(launcher(), start_new_session=True,
                                 env=dict(os.environ, MINTCARE_PAGE="diagnose" if issues else "dashboard"))
        except (OSError, subprocess.TimeoutExpired):
            pass
    return report


def weekly_summary(events, points, now=None, days=7):
    """What happened in the last few days (a week by default), and how the health score moved over that time."""
    now = now or time.time()
    week = [e for e in events if now - e.get("ts", 0) < days * 86400]
    count = lambda kind: sum(1 for e in week if e.get("kind") == kind and e.get("ok", True))
    recent = [p for p in points if now - p.get("ts", 0) < days * 86400]
    return {"cleaned": count("clean"), "repairs": count("repair"), "checkups": count("scheduled"),
            "score_now": recent[-1]["score"] if recent else None,
            "score_then": recent[0]["score"] if recent else None}


GPU_TEMPS_FILE = STATE / "gpu-temps.json"


def load_gpu_temps():
    try:
        return [float(t) for t in json.loads(GPU_TEMPS_FILE.read_text())][-60:]
    except (OSError, ValueError, TypeError):
        return []


def save_gpu_temps(temps):
    try:
        STATE.mkdir(parents=True, exist_ok=True)
        GPU_TEMPS_FILE.write_text(json.dumps(temps[-60:]))
    except OSError:
        pass


DRIVE_TEMPS_FILE = STATE / "drive-temps.json"


def record_drive_temp(device, temp, now=None):
    """Keep one reading per drive every ten minutes, for the last 1000 readings."""
    now = now or time.time()
    try:
        data = json.loads(DRIVE_TEMPS_FILE.read_text())
    except (OSError, ValueError):
        data = {}
    series = data.setdefault(device, [])
    if series and now - series[-1][0] < 600:
        return
    series.append([now, round(temp, 1)])
    data[device] = series[-1000:]
    try:
        STATE.mkdir(parents=True, exist_ok=True)
        DRIVE_TEMPS_FILE.write_text(json.dumps(data))
    except OSError:
        pass


def drive_temp_range(device, days=7, now=None):
    """(lowest, highest, readings) for a drive over the last few days, or None."""
    now = now or time.time()
    try:
        series = json.loads(DRIVE_TEMPS_FILE.read_text()).get(device, [])
    except (OSError, ValueError):
        return None
    temps = [t for ts, t in series if now - ts < days * 86400]
    return (min(temps), max(temps), len(temps)) if temps else None


CACHE_SIZES_FILE = STATE / "cache-sizes.json"


def record_cache_size(total, now=None):
    """Keep the total size of the cleanable junk, one reading every six hours, for the last 500 readings."""
    now = now or time.time()
    try:
        series = json.loads(CACHE_SIZES_FILE.read_text())
    except (OSError, ValueError):
        series = []
    if series and now - series[-1][0] < 6 * 3600:
        return
    series.append([now, total])
    try:
        STATE.mkdir(parents=True, exist_ok=True)
        CACHE_SIZES_FILE.write_text(json.dumps(series[-500:]))
    except OSError:
        pass


def cache_growth(days=30, now=None):
    """(bytes now minus bytes at the oldest reading in the window, days between them), or None."""
    now = now or time.time()
    try:
        series = json.loads(CACHE_SIZES_FILE.read_text())
    except (OSError, ValueError):
        return None
    window = [(ts, n) for ts, n in series if now - ts < days * 86400]
    if len(window) < 2:
        return None
    (t0, b0), (t1, b1) = window[0], window[-1]
    return b1 - b0, (t1 - t0) / 86400


def hidden_tips():
    return list(load_settings().get("hidden_tips", []))


def set_tip_hidden(check_id, hidden):
    """Hide or show one tip (an info-level check)."""
    st = load_settings()
    ids = [c for c in st.get("hidden_tips", []) if c != check_id]
    st["hidden_tips"] = ids + [check_id] if hidden else ids
    save_settings(st)


def dismissed_checks():
    """{check id: summary} of the warnings and problems the user dismissed."""
    raw = load_settings().get("dismissed_checks", {})
    return {k: v for k, v in raw.items() if isinstance(v, str)} if isinstance(raw, dict) else {}


def set_check_dismissed(check_id, summary):
    """Dismiss a check while it still says `summary`, or bring it back when `summary` is None."""
    st = load_settings()
    raw = st.get("dismissed_checks", {})
    cur = {k: v for k, v in raw.items() if k != check_id} if isinstance(raw, dict) else {}
    if summary is not None:
        cur[check_id] = summary
    st["dismissed_checks"] = cur
    save_settings(st)
