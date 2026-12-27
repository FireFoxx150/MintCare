"""Command-line interface: scripting and headless use."""

import argparse
import dataclasses
import json
import sys
from pathlib import Path

from . import __version__, checks, cleaner, maintenance, tweaks
from .runner import run_steps
from .util import human

COLORS = {"ok": "\033[32m", "info": "\033[34m", "warn": "\033[33m", "fail": "\033[31m"}
SYMBOL = {"ok": "✔", "info": "i", "warn": "!", "fail": "✖"}
RESET = "\033[0m"


def c(status, text):
    return f"{COLORS[status]}{text}{RESET}" if sys.stdout.isatty() else text


def plain(o):
    """Turn what the data modules return (dataclasses, tuples, sets, paths) into plain JSON types."""
    if dataclasses.is_dataclass(o) and not isinstance(o, type):
        return plain(dataclasses.asdict(o))
    if isinstance(o, dict):
        return {str(k): plain(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [plain(v) for v in o]
    if isinstance(o, set):
        return [plain(v) for v in sorted(o)]
    if isinstance(o, Path):
        return str(o)
    return o


def scrubbed(o):
    """The same data with every text value scrubbed (names, paths, IP and MAC addresses). Field names are left
    alone, so a user or host name that matches one can't rename a field."""
    from .report import _scrub
    if isinstance(o, dict):
        return {k: scrubbed(v) for k, v in o.items()}
    if isinstance(o, list):
        return [scrubbed(v) for v in o]
    return _scrub(o, True) if isinstance(o, str) else o


def emit(args, data):
    """Print data as JSON. Personal details are scrubbed unless --personal was given, the same rule the report
    follows."""
    data = plain(data)
    print(json.dumps(data if args.personal else scrubbed(data), indent=2, ensure_ascii=False))
    return 0


def add_json(parser):
    parser.add_argument("--json", action="store_true", help="print the result as JSON")
    parser.add_argument("--personal", action="store_true",
                        help="with --json: keep hostname, user name, addresses and serial numbers")


def cmd_scan(args):
    if args.json and args.fix:
        sys.exit("--json cannot be combined with --fix")
    results = []
    dismissed = maintenance.dismissed_checks()
    for chk in checks.CHECKS:
        r = checks.apply_dismissals({chk.id: chk.run()}, dismissed)[chk.id]
        results.append((chk, r))
        if not args.json:
            fix = f"  [fix: {r.fix.label}]" if r.fix and r.status != "ok" else ""
            print(f" {c(r.status, SYMBOL[r.status])} {chk.title:<28} {r.summary}{fix}")
    bad = [(k, r) for k, r in results if r.status in ("warn", "fail")]
    if args.json:
        emit(args, {"issues": len(bad), "checks": [
            {"id": k.id, "title": k.title, "category": k.category, "status": r.status, "summary": r.summary,
             "fix": r.fix.label if r.fix and r.status != "ok" else None} for k, r in results]})
        return 1 if any(r.status == "fail" for _x, r in results) else 0
    print(f"\n{len(bad)} issue(s) found.")
    if args.fix:
        fixable = [(k, r) for k, r in bad if r.fix and r.fix.kind in ("root", "user", "tweak")]
        root = [(k.id, k.title, r.fix.payload) for k, r in fixable if r.fix.kind == "root"]
        tw = [(k, tweaks.BY_ID[r.fix.payload]) for k, r in fixable if r.fix.kind == "tweak"]
        root += [("t-" + t.id, k.title, t.apply_script()) for k, t in tw if not t.user]
        user = [(k.id, k.title, r.fix.payload) for k, r in fixable if r.fix.kind == "user"]
        user += [("t-" + t.id, k.title, t.apply_script()) for k, t in tw if t.user]
        res = run_steps(user, root=False)
        res.update(run_steps(root, root=True))
        if not all(rc == 0 for rc in res.values()):
            return 1                            # a repair failed: say so, whatever the checks now show
        results = [(chk, checks.apply_dismissals({chk.id: chk.run()}, dismissed)[chk.id]) for chk in checks.CHECKS]
        print(f"\n{len([1 for _x, r in results if r.status in ('warn', 'fail')])} issue(s) remain after the repairs.")
    return 1 if any(r.status == "fail" for _x, r in results) else 0


def cmd_tweaks(args):
    if args.json and (args.apply or args.revert):
        sys.exit("--json only lists the tweaks; it cannot be combined with --apply or --revert")
    if not args.apply and not args.revert:
        if args.json:
            return emit(args, [{"id": t.id, "title": t.title, "category": t.category,
                                "state": t.state() if t.available() else "n/a", "recommended": t.recommended,
                                "revertible": bool(t.revert), "needs_root": not t.user} for t in tweaks.TWEAKS])
        for t in tweaks.TWEAKS:
            st = t.state() if t.available() else "n/a"
            rec = "*" if t.recommended else " "
            print(f" {rec} {t.id:<12} {st:<9} {t.title}")
        print("\n* = recommended.  Use --apply ID... / --apply recommended / --revert ID...")
        print("Profiles: " + ", ".join(f"profile:{p.id}" for p in tweaks.PROFILES) +
              "  (e.g. --apply profile:gaming)")
        return 0
    ids = args.apply or args.revert
    # --apply takes what is off; --revert takes only what MintCare applied and is still active. A tweak that
    # was already on before MintCare, or whose marker is gone, is never reverted.
    want = "mintcare" if args.revert else "off"
    if ids == ["recommended"]:
        ids = [t.id for t in tweaks.TWEAKS if t.recommended and t.available() and t.state() == want]
    elif len(ids) == 1 and ids[0].startswith("profile:"):
        prof = tweaks.PROFILE_BY_ID.get(ids[0][8:])
        if not prof:
            sys.exit("Profiles: " + ", ".join(p.id for p in tweaks.PROFILES))
        ids = [i for i in prof.tweaks if tweaks.BY_ID[i].available() and tweaks.BY_ID[i].state() == want]
        if not ids:
            print(f"Nothing in the {prof.title} profile is {'applied by MintCare' if args.revert else 'off'}.")
            return 0
    unknown = [i for i in ids if i not in tweaks.BY_ID]
    if unknown:
        sys.exit(f"Unknown tweak(s): {', '.join(unknown)}")
    missing = [i for i in ids if not tweaks.BY_ID[i].available()]
    if missing:
        sys.exit(f"Not available on this system: {', '.join(missing)}")
    not_ours = [i for i in ids if args.revert and tweaks.BY_ID[i].state() != "mintcare"]
    if not_ours:
        sys.exit(f"Not applied by MintCare, so not reverted: {', '.join(not_ours)}")
    if args.apply:
        steps = [(tweaks.BY_ID[i], tweaks.BY_ID[i].apply_script()) for i in ids]
    else:
        steps = [(tweaks.BY_ID[i], tweaks.BY_ID[i].revert_script()) for i in ids if tweaks.BY_ID[i].revert]
    res = {}
    for as_root in (False, True):          # desktop settings as you, system tweaks with one password prompt
        batch = [(t.id, t.title, script) for t, script in steps if t.user != as_root]
        if batch:
            res.update(run_steps(batch, root=as_root))
    return 0 if all(rc == 0 for rc in res.values()) else 1


def cmd_clean(args):
    items = [i for i in cleaner.ITEMS if i.available()]
    scripts, rows = {}, []
    for i in items:
        size, detail, scripts[i.id] = cleaner.measure(i)
        rows.append({"id": i.id, "title": i.title, "bytes": size, "detail": detail, "default": i.default})
        if not args.json:
            mark = "x" if i.default else " "
            print(f" [{mark}] {i.id:<11} {human(size) if size else '—':>9}  {i.title}: {detail}")
    if args.json:
        if args.run:
            sys.exit("--json only lists what can be cleaned; it cannot be combined with --run")
        return emit(args, rows)
    if not args.run:
        print("\nRun with --run to clean the [x] items, or --run ID... for specific ones.")
        return 0
    chosen = [i for i in items if (i.id in args.run if args.run != ["default"] else i.default)]
    user_rc = run_steps([(i.id, i.title, scripts[i.id]) for i in chosen if scripts[i.id]], root=False)
    root_rc = run_steps([(i.id, i.title, i.root_script) for i in chosen if i.root_script], root=True)
    return 0 if all(rc == 0 for rc in list(user_rc.values()) + list(root_rc.values())) else 1


def cmd_hardware(args):
    from . import hardware, boot
    if args.json:
        drives = hardware.drives()
        if not args.personal:
            for d in drives:
                d["serial"] = ""                 # serial numbers identify the machine, like the report
        return emit(args, {
            "inventory": [{"kind": k, "name": n, "detail": d} for k, n, d in hardware.inventory()],
            "drives": drives, "temperatures": hardware.sensors(),
            "fans": hardware.fans(), "voltages": hardware.voltages(),
            "throttling": [{"component": comp, "status": lvl, "detail": t} for comp, lvl, t in hardware.throttling()],
            "boot": {"times": boot.times(), "slowest": boot.blame(8)}})
    for kind, name, detail in hardware.inventory():
        print(f"{kind:9} {name}" + (f"  ({detail})" if detail else ""))
    print()
    print("Drives:")
    for d in hardware.drives():
        if "error" in d:
            print("  " + d["error"])
            continue
        st = "  ".join(f"{k.lower()} {v}" for k, v in d["stats"])
        print(f" {c(d['health'], SYMBOL[d['health']])} {d['device']:<13} {d['kind']:<4} {d['model']}  {st}")
        for lvl, t in d["notes"]:
            print(f"      {c(lvl, SYMBOL[lvl])} {t}")
    print("\nTemperatures:")
    for s_ in hardware.sensors():
        lvl = hardware.temp_level(s_)
        print(f" {c(lvl, SYMBOL[lvl])} {s_['label']:<26} {s_['temp']:5.1f}°C")
    for comp, lvl, t in hardware.throttling():
        print(f" {c(lvl, SYMBOL[lvl])} {comp}: {t}")
    if hardware.fans():
        print("\nFans:")
        for f in hardware.fans():
            print(f"   {f['label']:<26} {f['rpm']:5d} RPM")
    if hardware.voltages():
        print("\nVoltages:")
        for v in hardware.voltages():
            print(f"   {v['label']:<26} {v['volts']:5.2f} V")
    t = boot.times()
    if t.get("total"):
        print(f"\nBoot: {t['total']:.1f} s  (" +
              ", ".join(f"{k} {v:.1f}s" for k, v in t.items() if k != "total") + ")")
        for r in boot.blame(8):
            flag = " [blocks boot]" if r["critical"] else ""
            print(f"   {r['secs']:6.2f}s  {r['unit']}{flag}")
    return 0


def cmd_space(args):
    from . import space
    root = args.path or space.HOME
    tree, big = space.scan_tree(root)
    if args.json:
        snaps, note = space.snapshots()
        return emit(args, {
            "path": root, "bytes": tree.size, "files": tree.files,
            "children": [{"name": n.name, "bytes": n.size, "is_dir": n.is_dir} for n in tree.children[:15]],
            "largest_files": [{"bytes": size, "path": path} for size, path, _m in big[:15]],
            "timeshift": {"snapshots": len(snaps), "note": note}})
    print(f"{root}: {human(tree.size)} in {tree.files:,} files\n")
    for c in tree.children[:15]:
        pct = 100 * c.size / tree.size if tree.size else 0
        print(f" {human(c.size):>9} {pct:5.1f}%  {c.name}{'/' if c.is_dir else ''}")
    print("\nLargest files:")
    for size, path, _m in big[:15]:
        print(f" {human(size):>9}  {path}")
    snaps, note = space.snapshots()
    print(f"\nTimeshift: {len(snaps)} snapshot(s)" + (f" — {note}" if note else ""))
    return 0


def cmd_maintain(args):
    from . import maintenance
    rep = maintenance.run_maintenance(notify=not args.no_notify, on_line=print)
    return 1 if rep["issues"] else 0


def cmd_support_bundle(args):
    from . import report
    out = args.output or f"MintCare-support-{__import__('time').strftime('%Y-%m-%d')}.zip"
    report.write_support_bundle(out, progress=lambda m: print(m))
    print(f"Saved {out}")
    return 0


def cmd_report(args):
    from . import report
    out = args.output or f"MintCare-report-{__import__('time').strftime('%Y-%m-%d')}.html"
    report.write_html(out, private=not args.personal, progress=lambda m: print(m))
    print(f"Saved {out}")
    return 0


def cmd_backup(args):
    from . import backup
    b, rc = backup.config(), 0
    if b["dest"] or not b.get("restic_repo"):
        r = backup.run_backup(progress=lambda pct, text: print(f"\r{text}", end="", flush=True))
        print()
        print(f"Backup: {r['files']} changed file(s) -> {r['snapshot']}" if r["ok"] else f"Backup failed: {r['error']}")
        if r.get("warning"):
            print(f"  {r['warning']}")
        for path in r.get("skipped", []):
            print(f"  {path}")
        rc = 0 if r["ok"] else 1
    if b.get("restic_repo"):                       # the encrypted copy, once it has been set up
        ok, text = backup.restic_backup(b)
        print(f"Encrypted copy: {text}" if ok else f"Encrypted copy failed: {text}")
        rc = max(rc, 0 if ok else 1)
    return rc


def cmd_security(args):
    from . import lan, ports, secaudit
    fw = ports.firewall_enabled()
    listening = ports.listeners()
    findings = [{"status": st, "title": title, "detail": detail}
                for st, title, detail, *_rest in secaudit.audit()]
    findings += [{"status": st, "title": title, "detail": detail} for st, title, detail, *_rest in secaudit.system_items()]
    devices = lan.neighbours()
    rc = 1 if any(f["status"] == "fail" for f in findings) else 0
    if args.json:
        emit(args, {"firewall": fw, "listening": listening, "findings": findings, "network_devices": devices})
        return rc
    print(f"Firewall: {'on' if fw else 'off'}")
    print(f"\nListening ({len(listening)}):")
    for li in listening:
        print(f"  {li.proto:<4} {li.address}:{li.port:<6} {li.process}")
    print("\nChecks:")
    for f in findings:
        print(f" {c(f['status'], SYMBOL[f['status']])} {f['title']:<22} {f['detail']}")
    print(f"\n{len(devices)} device(s) seen on your network.")
    return rc


def cmd_packages(args):
    from . import packages
    n = args.top
    largest = [{"name": name, "bytes": size, "version": info.get("version", ""), "section": info.get("section", "")}
               for size, name, info in packages.largest(n=n)]
    held = packages.held()
    kernels = [{"version": k["version"], "running": k["running"], "newest": k["newest"], "bytes": k["size"]}
               for k in packages.kernels()]
    recent = [{"date": e["date"], "installed": [x["pkg"] for x in e["install"]],
               "upgraded": len(e["upgrade"]), "removed": len(e["remove"]) + len(e["purge"])}
              for e in packages.history()[:10]]
    if args.json:
        return emit(args, {"largest": largest, "held": held, "kernels": kernels, "recent_changes": recent})
    print("Largest packages:")
    for r in largest:
        print(f" {human(r['bytes']):>9}  {r['name']} {r['version']}")
    print(f"\nHeld back: {', '.join(held) if held else 'none'}")
    print("\nKernels:")
    for k in kernels:
        tag = " (running)" if k["running"] else " (newest)" if k["newest"] else ""
        print(f" {human(k['bytes']):>9}  {k['version']}{tag}")
    print("\nRecent changes:")
    for r in recent:
        print(f"  {r['date']}  +{len(r['installed'])} installed, {r['upgraded']} upgraded, {r['removed']} removed")
    return 0


def cmd_boot(args):
    from . import boot
    times, slow, chain = boot.times(), boot.blame(args.top), boot.critical_chain()
    if args.json:
        return emit(args, {"times": times, "slowest": slow, "critical_chain": chain})
    if times.get("total"):
        print(f"Boot: {times['total']:.1f} s  (" +
              ", ".join(f"{k} {v:.1f}s" for k, v in times.items() if k != "total") + ")")
    else:
        print("No boot timing is available.")
    for r in slow:
        flag = " [blocks boot]" if r["critical"] else ""
        print(f"  {r['secs']:6.2f}s  {r['unit']}{flag}")
    return 0


def cmd_flatpak(args):
    from . import flatpaks
    if not flatpaks.available():
        if args.json:
            return emit(args, {"available": False, "apps": [], "updates": 0})
        print("Flatpak is not installed.")
        return 0
    rows = []
    for a in flatpaks.apps():
        rating, score, why = flatpaks.risk(a["perms"])
        rows.append({"id": a["id"], "name": a["name"], "version": a["version"], "origin": a["origin"],
                     "install": a["install"], "size": a["size"], "sandbox": rating, "loosened": why})
    updates = flatpaks.updates_available()
    if args.json:
        return emit(args, {"available": True, "apps": rows, "updates": updates})
    for r in rows:
        extra = f"  loosened: {', '.join(r['loosened'])}" if r["loosened"] else ""
        print(f" {r['sandbox']:<8} {r['name']:<24} {r['version']:<12} {r['size']:>10}{extra}")
    print(f"\n{len(rows)} app(s), {updates} update(s) available.")
    return 0


def cmd_alerts(args):
    from . import alerts
    for text in alerts.check_now():
        print(text)
    return 0


def cmd_guard(args):
    from . import guard
    guard.watch()
    return 0


def main(argv):
    ap = argparse.ArgumentParser(prog="mintcare", description="Clean, optimise and repair Linux Mint.")
    ap.add_argument("--version", action="version", version=f"MintCare {__version__}")
    sub = ap.add_subparsers(dest="cmd")
    s = sub.add_parser("scan", help="diagnose the system")
    s.add_argument("--fix", action="store_true", help="automatically fix what can be fixed")
    t = sub.add_parser("tweaks", help="list, apply or revert optimisations")
    g = t.add_mutually_exclusive_group()
    g.add_argument("--apply", nargs="+", metavar="ID")
    g.add_argument("--revert", nargs="+", metavar="ID")
    add_json(s)
    add_json(t)
    add_json(sub.add_parser("hardware", help="disk SMART health, temperatures and boot time"))
    sb = sub.add_parser("support-bundle", help="zip of the health report, hardware and activity for asking for help")
    sb.add_argument("-o", "--output", help="file to write (default: MintCare-support-<date>.zip)")
    sub.add_parser("backup", help="back up your personal folders now (used by the backup timer)")
    rp = sub.add_parser("report", help="export an HTML health report")
    rp.add_argument("-o", "--output", help="file to write (default: MintCare-report-DATE.html)")
    rp.add_argument("--personal", action="store_true", help="keep hostname, user name and serial numbers")
    mt = sub.add_parser("maintain", help="scheduled check-up: scan, safe clean, notify")
    mt.add_argument("--no-notify", action="store_true")
    sub.add_parser("alerts", help="announce disk, battery and temperature problems that are new (used by the alerts timer)")
    sub.add_parser("guard", help="watch decoy files and check new downloads (used by the guard service)")
    sp = sub.add_parser("space", help="what's using disk space")
    sp.add_argument("path", nargs="?", help="folder to analyse (default: your home)")
    add_json(sp)
    cl = sub.add_parser("clean", help="show or remove junk")
    cl.add_argument("--run", nargs="*", metavar="ID",
                    help="clean the default items (no IDs) or the listed ones")
    add_json(cl)
    add_json(sub.add_parser("security", help="firewall, listening ports, security checks and network devices"))
    pk = sub.add_parser("packages", help="largest packages, held packages, kernels and recent changes")
    pk.add_argument("--top", type=int, default=15, metavar="N", help="how many large packages to list (default 15)")
    add_json(pk)
    bt = sub.add_parser("boot", help="boot time and the slowest start-up services")
    bt.add_argument("--top", type=int, default=8, metavar="N", help="how many services to list (default 8)")
    add_json(bt)
    add_json(sub.add_parser("flatpak", help="Flatpak apps, how tightly each is sandboxed, and updates"))
    a = ap.parse_args(argv)
    if a.cmd == "clean" and a.run == []:
        a.run = ["default"]
    return {"scan": cmd_scan, "tweaks": cmd_tweaks, "clean": cmd_clean, "hardware": cmd_hardware, "support-bundle": cmd_support_bundle, "space": cmd_space,
            "maintain": cmd_maintain, "report": cmd_report, "backup": cmd_backup, "alerts": cmd_alerts,
            "guard": cmd_guard, "security": cmd_security, "packages": cmd_packages, "boot": cmd_boot,
            "flatpak": cmd_flatpak}[a.cmd](a)
