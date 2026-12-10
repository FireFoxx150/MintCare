"""--json on the command line and the new security, packages, boot and flatpak commands. The data modules are
replaced with fixed answers, so nothing here reads the real system, runs as root or changes anything."""

import contextlib
import io
import json
import unittest
from pathlib import Path
from unittest import mock

from mintcare import boot, checks, cli, flatpaks, hardware, lan, packages, ports, secaudit


def run(*argv):
    """(exit code, stdout) of `mintcare ARGV`."""
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cli.main(list(argv))
    return rc, buf.getvalue()


def data(*argv):
    rc, text = run(*argv)
    return rc, json.loads(text)


class Plain(unittest.TestCase):
    def test_dataclasses_tuples_sets_and_paths_become_json_types(self):
        out = cli.plain({"l": ports.Listener("tcp", "0.0.0.0", 22, "sshd", 7), "t": (1, ("a", 2)),
                         "s": {"b", "a"}, "p": Path("/x/y")})
        self.assertEqual(out["l"]["port"], 22)
        self.assertEqual(out["t"], [1, ["a", 2]])
        self.assertEqual(out["s"], ["a", "b"])
        self.assertEqual(out["p"], "/x/y")
        json.dumps(out)


class DismissedWarnings(unittest.TestCase):
    """`mintcare scan` counts a dismissed warning as OK, and shows it again once its text changes."""

    def scan(self, dismissed):
        fake = [checks.Check("a", "Alpha", "System", lambda: checks.Result(checks.WARN, "disk is slow"))]
        with mock.patch.object(checks, "CHECKS", fake), \
                mock.patch.object(cli.maintenance, "dismissed_checks", return_value=dismissed):
            return data("scan", "--json")

    def test_a_dismissed_warning_is_not_counted(self):
        rc, out = self.scan({"a": "disk is slow"})
        self.assertEqual(out["issues"], 0)
        self.assertEqual(out["checks"][0]["status"], "ok")

    def test_a_dismissed_warning_returns_when_its_text_changes(self):
        rc, out = self.scan({"a": "disk was slow"})
        self.assertEqual(out["issues"], 1)
        self.assertEqual(out["checks"][0]["status"], "warn")


class Scrubbing(unittest.TestCase):
    def test_a_user_name_that_matches_a_field_name_does_not_rename_the_field(self):
        fake = [checks.Check("a", "Alpha", "System", lambda: checks.Result(checks.OK, "logged in as status"))]
        with mock.patch.object(checks, "CHECKS", fake), \
                mock.patch("mintcare.report.getpass.getuser", return_value="status"):
            _rc, d = data("scan", "--json")
        self.assertEqual(set(d["checks"][0]), {"id", "title", "category", "status", "summary", "fix"})
        self.assertEqual(d["checks"][0]["status"], "ok")
        self.assertEqual(d["checks"][0]["summary"], "logged in as user")


class Security(unittest.TestCase):
    def patches(self, audit_status="ok"):
        return (mock.patch.object(ports, "firewall_enabled", return_value=True),
                mock.patch.object(ports, "listeners", return_value=[ports.Listener("tcp", "0.0.0.0", 22, "sshd", 7)]),
                mock.patch.object(secaudit, "audit", return_value=[(audit_status, "SSH server", "Not installed", None)]),
                mock.patch.object(secaudit, "system_items", return_value=[("info", "Secure Boot", "Off")]),
                mock.patch.object(lan, "neighbours",
                                  return_value=[{"mac": "c2:ef:e7:16:16:eb", "ips": ["192.168.1.120"], "dev": "eth0"}]))

    def run_with(self, patches, *argv):
        with contextlib.ExitStack() as st:
            for p in patches:
                st.enter_context(p)
            return data(*argv)

    def test_json_has_the_expected_keys(self):
        rc, d = self.run_with(self.patches(), "security", "--json")
        self.assertEqual(rc, 0)
        self.assertEqual(set(d), {"firewall", "listening", "findings", "network_devices"})
        self.assertEqual(d["listening"][0]["port"], 22)
        self.assertEqual([f["title"] for f in d["findings"]], ["SSH server", "Secure Boot"])

    def test_addresses_are_scrubbed_unless_personal(self):
        _rc, d = self.run_with(self.patches(), "security", "--json")
        text = json.dumps(d)
        self.assertNotIn("192.168.1.120", text)
        self.assertNotIn("c2:ef:e7:16:16:eb", text)
        _rc, d = self.run_with(self.patches(), "security", "--json", "--personal")
        self.assertIn("192.168.1.120", json.dumps(d))

    def test_a_failed_finding_gives_exit_code_1(self):
        rc, _d = self.run_with(self.patches("fail"), "security", "--json")
        self.assertEqual(rc, 1)

    def test_text_output_still_prints(self):
        with contextlib.ExitStack() as st:
            for p in self.patches():
                st.enter_context(p)
            rc, text = run("security")
        self.assertEqual(rc, 0)
        self.assertIn("Firewall: on", text)
        self.assertIn("SSH server", text)


class Packages(unittest.TestCase):
    def test_json_shape(self):
        info = {"version": "1.0", "section": "utils"}
        hist = [{"date": "2026-11-30 07:29:38", "install": [{"pkg": "a", "auto": False}], "upgrade": [1, 2],
                 "remove": [], "purge": [3]}]
        with mock.patch.object(packages, "largest", return_value=[(5000, "big", info)]) as largest, \
                mock.patch.object(packages, "held", return_value=["held-one"]), \
                mock.patch.object(packages, "kernels", return_value=[
                    {"version": "7.0", "running": True, "newest": True, "packages": [], "size": 9}]), \
                mock.patch.object(packages, "history", return_value=hist):
            rc, d = data("packages", "--json", "--top", "3")
        largest.assert_called_once_with(n=3)
        self.assertEqual(rc, 0)
        self.assertEqual(d["largest"], [{"name": "big", "bytes": 5000, "version": "1.0", "section": "utils"}])
        self.assertEqual(d["held"], ["held-one"])
        self.assertEqual(d["recent_changes"][0], {"date": "2026-11-30 07:29:38", "installed": ["a"],
                                                  "upgraded": 2, "removed": 1})


class Boot(unittest.TestCase):
    def test_json_shape(self):
        with mock.patch.object(boot, "times", return_value={"kernel": 5.0, "total": 41.7}), \
                mock.patch.object(boot, "blame", return_value=[{"unit": "a.service", "secs": 2.0, "critical": True}]), \
                mock.patch.object(boot, "critical_chain", return_value={"a.service": 2.0}):
            rc, d = data("boot", "--json")
        self.assertEqual((rc, d["times"]["total"], d["slowest"][0]["unit"]), (0, 41.7, "a.service"))
        self.assertEqual(d["critical_chain"], {"a.service": 2.0})


class Flatpak(unittest.TestCase):
    def test_not_installed(self):
        with mock.patch.object(flatpaks, "available", return_value=False):
            rc, d = data("flatpak", "--json")
        self.assertEqual((rc, d), (0, {"available": False, "apps": [], "updates": 0}))

    def test_apps_get_a_sandbox_rating(self):
        app = {"id": "org.x.App", "name": "App", "version": "1", "origin": "flathub", "install": "system",
               "size": "1 MB", "perms": {}}
        with mock.patch.object(flatpaks, "available", return_value=True), \
                mock.patch.object(flatpaks, "apps", return_value=[app]), \
                mock.patch.object(flatpaks, "risk", return_value=("moderate", 2, ["x11 windowing"])), \
                mock.patch.object(flatpaks, "updates_available", return_value=4):
            rc, d = data("flatpak", "--json")
        self.assertEqual(rc, 0)
        self.assertEqual(d["updates"], 4)
        self.assertEqual((d["apps"][0]["sandbox"], d["apps"][0]["loosened"]), ("moderate", ["x11 windowing"]))


class Existing(unittest.TestCase):
    def test_scan_json_and_exit_code(self):
        fake = [checks.Check("a", "Alpha", "System", lambda: checks.Result(checks.OK, "fine")),
                checks.Check("b", "Beta", "System", lambda: checks.Result(checks.FAIL, "broken",
                                                                          checks.Fix("root", "x", "Repair")))]
        with mock.patch.object(checks, "CHECKS", fake):
            rc, d = data("scan", "--json")
        self.assertEqual(rc, 1)
        self.assertEqual(d["issues"], 1)
        self.assertEqual([c["id"] for c in d["checks"]], ["a", "b"])
        self.assertEqual(d["checks"][1]["fix"], "Repair")
        self.assertIsNone(d["checks"][0]["fix"])

    def test_scan_json_without_a_failure_exits_0(self):
        fake = [checks.Check("a", "Alpha", "System", lambda: checks.Result(checks.WARN, "meh"))]
        with mock.patch.object(checks, "CHECKS", fake):
            rc, d = data("scan", "--json")
        self.assertEqual((rc, d["issues"]), (0, 1))

    def test_hardware_serials_are_blank_unless_personal(self):
        def drives():
            return [{"model": "M", "serial": "AA123", "device": "/dev/sda"}]
        with mock.patch.object(hardware, "drives", drives), \
                mock.patch.object(hardware, "inventory", return_value=[("cpu", "Chip", "8 cores")]), \
                mock.patch.object(hardware, "sensors", return_value=[]), \
                mock.patch.object(hardware, "throttling", return_value=[("CPU", "ok", "cool")]), \
                mock.patch.object(boot, "times", return_value={"total": 1.0}), \
                mock.patch.object(boot, "blame", return_value=[]):
            _rc, d = data("hardware", "--json")
            self.assertEqual(d["drives"][0]["serial"], "")
            _rc, d = data("hardware", "--json", "--personal")
            self.assertEqual(d["drives"][0]["serial"], "AA123")
        self.assertEqual(d["inventory"][0], {"kind": "cpu", "name": "Chip", "detail": "8 cores"})

    def test_hardware_lists_fans_and_voltages(self):
        fans = [{"label": "CPU Fan", "rpm": 1161}]
        volts = [{"label": "+5V", "volts": 5.014}]
        with mock.patch.object(hardware, "drives", return_value=[]), \
                mock.patch.object(hardware, "inventory", return_value=[]), \
                mock.patch.object(hardware, "sensors", return_value=[]), \
                mock.patch.object(hardware, "throttling", return_value=[]), \
                mock.patch.object(hardware, "fans", return_value=fans), \
                mock.patch.object(hardware, "voltages", return_value=volts), \
                mock.patch.object(boot, "times", return_value={}), \
                mock.patch.object(boot, "blame", return_value=[]):
            _rc, d = data("hardware", "--json")
            self.assertEqual((d["fans"], d["voltages"]), (fans, volts))
            rc, text = run("hardware")
        self.assertEqual(rc, 0)
        self.assertIn("1161 RPM", text)
        self.assertIn("5.01 V", text)

    def test_json_cannot_be_mixed_with_actions(self):
        for argv in (["scan", "--json", "--fix"], ["tweaks", "--json", "--apply", "bbr"],
                     ["clean", "--json", "--run"]):
            with self.subTest(argv=argv), self.assertRaises(SystemExit):
                with contextlib.redirect_stdout(io.StringIO()):
                    cli.main(argv)


if __name__ == "__main__":
    unittest.main()
