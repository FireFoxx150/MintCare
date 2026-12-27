"""Software sources, open ports, self-update and the health trend."""
import hashlib
import io
import os
import shutil
import subprocess
import time
from pathlib import Path
from unittest import mock

from mintcare import maintenance, ports, selfupdate, sources
from tests.helpers import TempDirTest

LIST = """# deb cdrom:[Linux Mint 22.3 _Zena_ - Release amd64]/ zena contrib main
deb http://packages.linuxmint.com zena main upstream #id:linuxmint_main
deb [arch=amd64 signed-by=/nonexistent/key.gpg] https://example.com/apt stable main
deb http://ppa.launchpadcontent.net/someone/tool/ubuntu jammy main
# deb http://ppa.launchpadcontent.net/old/thing/ubuntu noble main
deb http://packages.linuxmint.com zena main upstream
"""
DEB822 = """Types: deb
URIs: https://brave-browser-apt-release.s3.brave.com
Suites: stable
Components: main
Signed-By: /usr/share/keyrings/brave.gpg

Types: deb
URIs: https://off.example.org/repo
Suites: stable
Components: main
Enabled: no
"""


class Sources(TempDirTest):
    def setUp(self):
        super().setUp()
        root = Path(self.tmp)
        (root / "sources.list.d").mkdir()
        (root / "lists").mkdir()
        (root / "sources.list.d" / "mixed.list").write_text(LIST)
        (root / "sources.list.d" / "brave.sources").write_text(DEB822)
        (root / "lists" / "packages.linuxmint.com_dists_zena_Release").write_text("x")
        self._old = (sources.SOURCES_DIR, sources.MAIN_LIST, sources.LISTS_DIR, maintenance.STATE)
        sources.SOURCES_DIR, sources.MAIN_LIST, sources.LISTS_DIR = root / "sources.list.d", root / "none", root / "lists"
        maintenance.STATE = root / "state"

    def tearDown(self):
        sources.SOURCES_DIR, sources.MAIN_LIST, sources.LISTS_DIR, maintenance.STATE = self._old
        super().tearDown()

    def by_label(self):
        out = {}
        for s_ in sources.analyse():
            out.setdefault(s_.label, []).append(s_)
        return out

    def test_parsing_both_formats(self):
        srcs = sources.sources()
        self.assertFalse(any("cdrom" in s_.uri for s_ in srcs))
        labels = [s_.label for s_ in srcs]
        self.assertIn("ppa:someone/tool", labels)
        self.assertIn("brave-browser-apt-release.s3.brave.com", labels)
        off = [s_ for s_ in srcs if not s_.enabled]
        self.assertEqual({s_.label for s_ in off}, {"ppa:old/thing", "off.example.org"})
        brave = next(s_ for s_ in srcs if "brave" in s_.uri)
        self.assertEqual((brave.fmt, brave.suite, brave.signed_by), ("deb822", "stable", "/usr/share/keyrings/brave.gpg"))

    def test_problems(self):
        with mock.patch.object(sources, "ubuntu_codename", return_value="noble"):
            b = self.by_label()
        mint = b["packages.linuxmint.com"]
        self.assertEqual(mint[0].health, "ok")                       # has a Release file
        self.assertTrue(any("Duplicate" in t for _l, t in mint[1].problems))
        ppa = b["ppa:someone/tool"][0]
        self.assertTrue(any("jammy" in t for _l, t in ppa.problems))
        third = b["example.com"][0]
        self.assertEqual(third.health, "fail")
        self.assertTrue(any("key file" in t for _l, t in third.problems))

    def test_lists_name(self):
        self.assertEqual(sources.lists_name("http://security.ubuntu.com/ubuntu/", "noble-security"),
                         "security.ubuntu.com_ubuntu_dists_noble-security")
        self.assertEqual(sources.lists_name("https://u:p@host/repo", "./"), "host_repo_.")

    def test_apt_update_errors_map_to_sources(self):
        out = ("Hit:1 http://packages.linuxmint.com zena InRelease\n"
               "Err:2 https://example.com/apt stable InRelease\n"
               "  404  Not Found [IP: 1.2.3.4 443]\n"
               "W: GPG error: https://example.com/apt stable InRelease: NO_PUBKEY ABCDEF\n")
        data = sources.save_test(out)
        self.assertEqual(data["errors"][0]["uri"], "https://example.com/apt")
        self.assertIn("404", data["errors"][0]["text"])
        third = self.by_label()["example.com"][0]
        self.assertTrue(any("last test" in t for _l, t in third.problems))
        self.assertTrue(any("NO_PUBKEY" in t for _l, t in third.problems))

    def test_toggle_script_round_trip(self):
        f = sources.SOURCES_DIR / "mixed.list"
        src = next(s_ for s_ in sources.sources() if s_.label == "ppa:someone/tool")
        script = sources.toggle_script(src, enable=False).replace("/var/lib/mintcare/", self.tmp + "/")
        subprocess.run(["bash", "-c", script], check=True, capture_output=True)
        self.assertIn("# mintcare-disabled: deb http://ppa", f.read_text())
        again = next(s_ for s_ in sources.sources() if s_.label == "ppa:someone/tool")
        self.assertFalse(again.enabled)
        self.assertTrue(again.mintcare_disabled)
        subprocess.run(["bash", "-c", sources.toggle_script(again, enable=True).replace("/var/lib/mintcare/",
                                                                                       self.tmp + "/")],
                       check=True, capture_output=True)
        self.assertEqual(f.read_text(), LIST)

    def test_deb822_toggle(self):
        f = sources.SOURCES_DIR / "brave.sources"
        src = next(s_ for s_ in sources.sources() if "brave" in s_.uri)
        subprocess.run(["bash", "-c", sources.toggle_script(src, False).replace("/var/lib/mintcare/", self.tmp + "/")],
                       check=True, capture_output=True)
        self.assertFalse(next(s_ for s_ in sources.sources() if "brave" in s_.uri).enabled)
        src = next(s_ for s_ in sources.sources() if "brave" in s_.uri)
        subprocess.run(["bash", "-c", sources.toggle_script(src, True).replace("/var/lib/mintcare/", self.tmp + "/")],
                       check=True, capture_output=True)
        self.assertTrue(next(s_ for s_ in sources.sources() if "brave" in s_.uri).enabled)
        self.assertNotIn("X-MintCare", f.read_text())


SS = """udp UNCONN 0 0 0.0.0.0:5353 0.0.0.0:*
udp UNCONN 0 0 *:56095 *:* users:(("firefox-bin",pid=14655,fd=224))
tcp LISTEN 0 4096 127.0.0.1:631 0.0.0.0:*
tcp LISTEN 0 128 0.0.0.0:22 0.0.0.0:* users:(("sshd",pid=900,fd=3))
tcp LISTEN 0 50 *:60000 *:*
udp UNCONN 0 0 [fe80::1]%enp4s0:546 [::]:*
"""


class Ports(TempDirTest):
    def services(self, fw):
        with mock.patch.object(ports, "firewall_enabled", return_value=fw):
            return {(x["proto"], x["port"]): x for x in ports.services(ports.parse_ss(SS))}

    def test_scopes_and_levels_with_firewall(self):
        s_ = self.services(True)
        self.assertEqual(s_[("tcp", 631)]["scope"], "local")
        self.assertEqual(s_[("udp", 546)]["scope"], "link")
        self.assertEqual(s_[("tcp", 22)]["level"], "info")            # risky but firewalled
        self.assertEqual(s_[("tcp", 22)]["unit"], "ssh.service")
        self.assertEqual(s_[("udp", 56095)]["level"], "ok")           # browser's temporary port
        self.assertEqual(s_[("tcp", 60000)]["level"], "info")         # unknown -> identify
        self.assertIsNone(s_[("udp", 5353)]["unit"])                  # never offer to stop Avahi

    def test_no_firewall_warns(self):
        s_ = self.services(False)
        self.assertEqual(s_[("tcp", 22)]["level"], "warn")
        self.assertEqual(s_[("tcp", 60000)]["level"], "warn")

    def test_root_scan_parse(self):
        names, details, ufw = ports.parse_root_scan(
            ["@@SS", 'tcp LISTEN 0 50 *:60000 *:* users:(("rustdesk",pid=5,fd=9))',
             "@@PROC", "5\t/usr/bin/rustdesk\trustdesk.service",
             "@@UFW", "Status: active", "Default: deny (incoming)"])
        self.assertEqual(names[("tcp", 60000)], "rustdesk")
        self.assertEqual(details[("tcp", 60000)], {"exe": "/usr/bin/rustdesk", "unit": "rustdesk.service"})
        self.assertEqual(ufw, ["Status: active", "Default: deny (incoming)"])

    def test_unknown_port_explained(self):
        items = [ports.Listener("tcp", "0.0.0.0", 60000)]
        details = {("tcp", 60000): {"exe": "/usr/bin/rustdesk", "unit": "rustdesk.service"}}
        packaged = lambda exe: ("rustdesk", "Remote desktop software")
        s_ = ports.services(items, {("tcp", 60000): "rustdesk"}, details, owner_of=packaged)[0]
        self.assertIn("rustdesk package", s_["advice"])
        self.assertIn("rustdesk.service", s_["advice"])
        stray = ports.services(items, {}, details, owner_of=lambda exe: (None, None))[0]
        self.assertEqual(stray["level"], "warn")
        self.assertIn("isn't from any installed package", stray["advice"])

    def test_owner_of_a_real_program(self):
        pkg, _summary = ports.owner("/bin/ls")                     # merged /usr: listed as /usr/bin/ls
        self.assertIn(pkg, ("coreutils", "coreutils-from-uutils"))   # newer Ubuntu ships the uutils version


class SelfUpdate(TempDirTest):
    def test_versions(self):
        self.assertTrue(selfupdate.is_newer("1.7.0", "1.6.1"))
        self.assertTrue(selfupdate.is_newer("v1.10.0", "1.9.9"))
        self.assertFalse(selfupdate.is_newer("1.6.1", "1.6.1"))
        self.assertFalse(selfupdate.is_newer("1.6", "1.6.1"))

    def test_a_build_suffix_is_not_part_of_the_number(self):
        self.assertTrue(selfupdate.is_newer("1.12.12", "1.12.11+local6"))
        self.assertFalse(selfupdate.is_newer("1.12.11", "1.12.11+local6"))

    def _info(self, data, digest):
        src = Path(self.tmp) / "pkg.deb"
        src.write_bytes(data)
        return {"asset": src.as_uri(), "asset_name": "mintcare_9.9.9_all.deb", "size": len(data), "sha256": digest}

    def test_download_verifies_checksum(self):
        data = os.urandom(5000)
        good = self._info(data, hashlib.sha256(data).hexdigest())
        self.assertEqual(selfupdate.download(good), data)
        bad = self._info(data, "0" * 64)
        with self.assertRaises(RuntimeError):
            selfupdate.download(bad)
        with self.assertRaises(RuntimeError):
            selfupdate.download(self._info(data, None))

    def _run_install(self, body):
        """Run a root step's body with a stub apt-get that records the package it was given."""
        bindir = Path(self.tmp) / "bin"
        bindir.mkdir(exist_ok=True)
        apt = bindir / "apt-get"
        apt.write_text('#!/bin/sh\ncp "$3" "$RECORD"\n')
        apt.chmod(0o755)
        deb = bindir / "dpkg-deb"                 # the checks read the package's fields: a stand-in package
        deb.write_text('#!/bin/sh\ncase "$3" in Package) echo mintcare;; Architecture) echo all;; Version) echo 9.9.9;; esac\n')
        deb.chmod(0o755)
        (bindir / "dpkg-query").write_text("#!/bin/sh\nexit 1\n")   # nothing installed yet
        (bindir / "dpkg-query").chmod(0o755)
        record = Path(self.tmp) / "installed.deb"
        env = dict(os.environ, PATH=f"{bindir}:{os.environ['PATH']}", RECORD=str(record))
        done = subprocess.run(["bash", "-c", body], env=env, capture_output=True, text=True)
        return done, record

    def test_install_step_installs_the_checked_copy(self):
        data = os.urandom(5000)
        done, record = self._run_install(
            selfupdate.install_step(data, hashlib.sha256(data).hexdigest(), "9.9.9")[2])
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(record.read_bytes(), data)

    def test_install_step_installs_nothing_when_the_checksum_is_wrong(self):
        data = os.urandom(5000)
        done, record = self._run_install(selfupdate.install_step(data, "0" * 64, "9.9.9")[2])
        self.assertNotEqual(done.returncode, 0)
        self.assertFalse(record.exists())

    def test_install_step_needs_a_lowercase_hex_checksum(self):
        for bad in (None, "", "not-a-digest", "A" * 64):
            with self.subTest(checksum=bad), self.assertRaises(ValueError):
                selfupdate.install_step(b"x", bad, "9.9.9")

    def test_the_live_answer_is_used_only_for_the_release_the_user_agreed_to(self):
        live = {"version": "9.9.9", "asset": None}
        with mock.patch.object(selfupdate, "check", return_value=live):
            self.assertIs(selfupdate.latest_for("9.9.9"), live)
            self.assertIsNone(selfupdate.latest_for("9.9.8"))


class Trend(TempDirTest):
    def test_close_points_replace_previous(self):
        old = (maintenance.STATE, maintenance.SCORES_FILE)
        maintenance.STATE, maintenance.SCORES_FILE = Path(self.tmp), Path(self.tmp) / "scores.jsonl"
        try:
            maintenance.record_score(80, {"warn": 2})
            maintenance.record_score(85, {"warn": 1})            # within 30 min: replaces
            self.assertEqual([p["score"] for p in maintenance.scores()], [85])
            with mock.patch.object(time, "time", return_value=time.time() + 3600):
                maintenance.record_score(90, {})
            self.assertEqual([p["score"] for p in maintenance.scores()], [85, 90])
        finally:
            maintenance.STATE, maintenance.SCORES_FILE = old


class Packages(TempDirTest):
    HIST = """Start-Date: 2026-10-07  13:36:47
Commandline: apt install foo
Requested-By: matthew (1000)
Install: foo:amd64 (1.0), libfoo1:amd64 (1.0, automatic)
End-Date: 2026-10-07  13:36:50

Start-Date: 2026-10-08  10:00:00
Commandline: apt-get remove bar
Remove: bar:amd64 (2.0)
End-Date: 2026-10-08  10:00:05
"""

    def test_history_parsing_and_undo(self):
        from mintcare import packages
        (Path(self.tmp) / "history.log").write_text(self.HIST)
        old = packages.HISTORY
        packages.HISTORY = Path(self.tmp)
        try:
            h = packages.history()
        finally:
            packages.HISTORY = old
        self.assertEqual([e["date"][:10] for e in h], ["2026-10-08", "2026-10-07"])   # newest first
        inst = h[1]["install"]
        self.assertEqual([(p["pkg"], p["auto"]) for p in inst], [("foo", False), ("libfoo1", True)])
        pk = {"foo": {"size": 1, "priority": "optional", "essential": False}, "libfoo1": {"size": 1}}
        self.assertEqual(packages.undo_candidates(h[1], pk), ["foo"])     # automatic deps aren't listed

    def test_protected(self):
        from mintcare import packages
        self.assertTrue(packages.protected("mintupdate", {}))
        self.assertTrue(packages.protected("whatever", {"essential": True}))
        self.assertFalse(packages.protected("vlc", {"priority": "optional"}))


class Backup(TempDirTest):
    def test_snapshots_hardlink_unchanged_files(self):
        from mintcare import backup
        src = Path(self.tmp) / "home" / "Docs"
        (src / "sub").mkdir(parents=True)
        (src / "a.txt").write_text("one")
        (src / "sub" / "b.txt").write_text("two")
        (src / ".cache").mkdir()
        (src / ".cache" / "junk").write_text("x")
        dest = Path(self.tmp) / "dest"
        dest.mkdir()
        old_home, old_state = backup.HOME, maintenance.STATE
        backup.HOME, maintenance.STATE = Path(self.tmp) / "home", Path(self.tmp) / "state"
        maintenance.STATE.mkdir()
        cfg = {"dest": str(dest), "folders": [str(src)], "keep": 2, "excludes": backup.DEFAULT_EXCLUDES}
        try:
            r1 = backup.run_backup(cfg)
            self.assertTrue(r1["ok"], r1)
            s1 = backup.snapshots(str(dest))[0]
            self.assertTrue((s1 / "Docs" / "a.txt").exists())
            self.assertFalse((s1 / "Docs" / ".cache").exists())          # excluded
            s1.rename(s1.with_name("2000-01-01_00-00"))
            (src / "a.txt").write_text("changed")
            self.assertTrue(backup.run_backup(cfg)["ok"])
            new, old = backup.snapshots(str(dest))
            self.assertEqual(os.stat(new / "Docs/sub/b.txt").st_ino, os.stat(old / "Docs/sub/b.txt").st_ino)
            self.assertEqual((new / "Docs/a.txt").read_text(), "changed")
            self.assertEqual((old / "Docs/a.txt").read_text(), "one")
        finally:
            backup.HOME, maintenance.STATE = old_home, old_state


class FakeRsync:
    """Stands in for rsync inside run_backup: makes the folder it is asked to write, prints `lines`, exits with `rc`."""
    def __init__(self, rc, lines=()):
        self.rc, self.lines = rc, lines

    def Popen(self, args, **_kw):
        Path(args[-1]).mkdir(parents=True)
        proc = mock.Mock()
        proc.stdout = io.StringIO("".join(line + "\n" for line in self.lines))
        proc.wait.return_value = self.rc
        return proc


class PartialCopies(TempDirTest):
    def setUp(self):
        super().setUp()
        from mintcare import backup
        self.backup = backup
        self.home, self.dest = Path(self.tmp) / "home", Path(self.tmp) / "dest"
        (self.home / "Docs").mkdir(parents=True)
        (self.home / "Docs" / "a.txt").write_text("one")
        self.dest.mkdir()
        self.old_home, self.old_state = backup.HOME, maintenance.STATE
        backup.HOME, maintenance.STATE = self.home, Path(self.tmp) / "state"
        maintenance.STATE.mkdir()

    def tearDown(self):
        self.backup.HOME, maintenance.STATE = self.old_home, self.old_state
        super().tearDown()

    def copy(self, rc, lines=()):
        """One backup, with rsync replaced by FakeRsync(rc, lines)."""
        cfg = {"dest": str(self.dest), "folders": [str(self.home / "Docs")], "excludes": []}
        with mock.patch.object(self.backup, "subprocess") as sp:
            sp.Popen = FakeRsync(rc, lines).Popen
            return self.backup.run_backup(cfg)

    def partials(self):
        return [p.name for p in self.backup.root(self.dest).iterdir() if p.name.endswith(".partial")]

    def test_exit_23_is_incomplete_and_names_the_skipped_file(self):
        lines = ['rsync: [sender] send_files failed to open "/home/u/Docs/secret.txt": Permission denied (13)',
                 "rsync error: some files/attrs were not transferred (see previous errors) (code 23)"]
        result = self.copy(23, lines)
        self.assertFalse(result["ok"], result)
        self.assertEqual(result["skipped"], ["/home/u/Docs/secret.txt"])
        self.assertIn("incomplete", result["error"])
        self.assertNotIn("secret.txt", (maintenance.STATE / "last-backup.json").read_text())
        self.assertEqual(self.backup.snapshots(self.dest), [])            # not listed as a snapshot
        self.assertTrue(Path(result["snapshot"]).name.endswith(".incomplete"))
        self.assertEqual(self.partials(), [])

    def test_an_incomplete_run_keeps_the_last_complete_snapshot(self):
        first = self.copy(0)
        self.assertTrue(first["ok"], first)
        second = self.copy(23, ['rsync: send_files failed to open "/home/u/Docs/x": Permission denied (13)'])
        self.assertFalse(second["ok"], second)
        self.assertEqual([p.name for p in self.backup.snapshots(self.dest)], [Path(first["snapshot"]).name])
        self.assertEqual(os.readlink(self.backup.root(self.dest) / "latest"), Path(first["snapshot"]).name)

    def test_files_that_vanish_leave_a_complete_backup_with_a_warning(self):
        result = self.copy(24, ['file has vanished: "/home/u/Docs/tmp.txt"'])
        self.assertTrue(result["ok"], result)
        self.assertIn("disappeared", result["warning"])
        self.assertEqual([p.name for p in self.backup.snapshots(self.dest)], [Path(result["snapshot"]).name])

    def test_the_error_mentions_a_complete_backup_only_when_there_is_one(self):
        lines = ['rsync: send_files failed to open "/home/u/Docs/x": Permission denied (13)']
        self.assertNotIn("last complete backup", self.copy(23, lines)["error"])
        (self.backup.root(self.dest) / "2001-01-01_00-00").mkdir()
        for p in self.backup.incomplete(self.dest):
            shutil.rmtree(p)            # its name holds this minute, which a second run would refuse
        self.assertIn("last complete backup", self.copy(23, lines)["error"])

    def test_a_full_disk_at_the_source_record_is_a_plain_failure(self):
        write = Path.write_text

        def full(path, *a, **k):
            if path.name == self.backup.SOURCES_FILE:
                raise OSError(28, "No space left on device")
            return write(path, *a, **k)
        with mock.patch.object(Path, "write_text", full):
            result = self.copy(0)
        self.assertFalse(result["ok"], result)
        self.assertIn("No space left", result["error"])
        self.assertEqual((self.backup.snapshots(self.dest), self.partials()), ([], []))

    def test_keep_below_one_still_keeps_the_newest_snapshot(self):
        import itertools
        names = (f"2001-01-01_00-{i:02d}" for i in itertools.count())     # one name per run, even in one minute
        cfg = {"dest": str(self.dest), "folders": [str(self.home / "Docs")], "excludes": [], "keep": 0}
        with mock.patch.object(self.backup.time, "strftime", side_effect=lambda *_a: next(names)), \
                mock.patch.object(self.backup, "subprocess") as sp:
            sp.Popen = FakeRsync(0).Popen
            for _ in range(2):
                self.assertTrue(self.backup.run_backup(cfg)["ok"])
        self.assertEqual(len(self.backup.snapshots(self.dest)), 1)

    def test_a_failed_copy_leaves_no_partial_folder(self):
        self.assertFalse(self.copy(11, ["rsync: write failed on a file"])["ok"])
        self.assertEqual(self.partials(), [])

    def test_leftover_partial_folders_are_not_snapshots(self):
        (self.backup.root(self.dest) / "2000-01-01_00-00.partial").mkdir(parents=True)
        result = self.copy(0)
        self.assertTrue(result["ok"], result)
        self.assertEqual([p.name for p in self.backup.snapshots(self.dest)], [Path(result["snapshot"]).name])


class Estimate(TempDirTest):
    def test_folders_the_backup_skips_are_not_counted(self):
        from mintcare import backup
        docs = Path(self.tmp) / "Docs"
        for rel, size in (("a.txt", 100), ("node_modules/big.bin", 1 << 20), (".cache/x.bin", 1 << 20),
                          ("notes.tmp", 1 << 20)):
            (docs / rel).parent.mkdir(parents=True, exist_ok=True)
            (docs / rel).write_bytes(b"x" * size)
        everything = backup.estimate([str(docs)], excludes=[])
        kept = backup.estimate([str(docs)], excludes=backup.DEFAULT_EXCLUDES)
        self.assertGreaterEqual(everything, 3 << 20)
        self.assertLess(kept, 1 << 20)
