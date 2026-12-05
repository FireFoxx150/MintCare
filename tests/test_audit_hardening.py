"""Hardening from the security audit: isolated root Python, quoted root-script values, a speed test that
stays on its own host, and reports and history that only their owner can read."""
import http.server
import os
import shlex
import stat
import subprocess
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from mintcare import boot, checks, maintenance, packages, report, sources, troubleshoot


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


def shell_words(script):
    """Split a script the way a shell would, so an unquoted ';' or '|' comes out as its own word."""
    return list(shlex.shlex(script, posix=True, punctuation_chars=True))


class IsolatedRootPython(unittest.TestCase):
    """Root batches run `python3 -I -c`, so nothing in the working directory can shadow a module."""

    def test_replace_in_file_uses_isolated_mode_and_still_works(self):
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / "sources.list"
            target.write_text("deb http://old.example/ubuntu noble main\n")
            cmd = packages._replace_in_file(target, "old.example", "new.example")
            self.assertIn("python3 -I -c", cmd)
            subprocess.run(["sh", "-c", cmd], check=True)
            self.assertEqual(target.read_text(), "deb http://new.example/ubuntu noble main\n")

    def test_source_toggle_uses_isolated_mode(self):
        src = mock.Mock(file="/etc/apt/sources.list", line=3, fmt="list")
        self.assertIn("python3 -I -c", sources.toggle_script(src, True))


class QuotedRootScripts(unittest.TestCase):
    """A value that comes from outside MintCare is one word to the shell, whatever characters it has."""

    NASTY = "evil; touch /tmp/pwned #.service"

    def test_boot_service_scripts_keep_the_unit_name_in_one_word(self):
        for script in (boot.disable_script(self.NASTY), boot.enable_script(self.NASTY)):
            with self.subTest(script=script):
                words = shlex.split(script)
                self.assertIn(self.NASTY, words)
                self.assertNotIn(";", words)
                self.assertIn(f"{boot.UNIT_MARKERS}/{self.NASTY}", words)

    def test_failed_system_units_are_quoted(self):
        listing = "evil;touch.service loaded failed failed Something\n"
        with mock.patch.object(checks, "out", return_value=listing):
            payload = checks.c_failed_units().fix.payload
        first = shell_words(payload.splitlines()[0])
        self.assertEqual(first[:3], ["systemctl", "restart", "evil;touch.service"])

    def test_failed_user_units_are_quoted(self):
        listing = "a;id.service loaded failed failed Something\n"
        with mock.patch.object(checks, "out", return_value=listing):
            payload = checks.c_user_failed_units().fix.payload
        first = shell_words(payload.splitlines()[0])
        self.assertEqual(first[:4], ["systemctl", "--user", "restart", "a;id.service"])

    def test_hosts_entry_is_one_word_with_a_real_tab(self):
        with mock.patch.object(checks.socket, "gethostname", return_value="my'pc"), \
                mock.patch.object(checks, "read", return_value="127.0.0.1 localhost\n"):
            payload = checks.c_hostname().fix.payload
        words = shlex.split(payload)
        self.assertEqual(words[:2], ["echo", "127.0.1.1\tmy'pc"])
        self.assertEqual(words[2:], [">>", "/etc/hosts"])

    def test_home_folder_path_is_quoted(self):
        with tempfile.TemporaryDirectory() as d:
            home = Path(d) / "my home; id"
            home.mkdir(mode=0o755)
            os.chmod(home, 0o755)
            with mock.patch.object(checks.Path, "home", return_value=home):
                payload = checks.c_home_perms().fix.payload
        self.assertEqual(shlex.split(payload), ["chmod", "750", str(home)])


class RedirectHandler(http.server.BaseHTTPRequestHandler):
    other = ""

    def do_GET(self):
        if self.path.startswith("/__down?bytes=0"):
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        self.send_response(302)
        self.send_header("Location", f"{self.other}/elsewhere")
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_POST = do_GET

    def log_message(self, *a):
        pass


class CountingHandler(http.server.BaseHTTPRequestHandler):
    hits = 0

    def do_GET(self):
        type(self).hits += 1
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    do_POST = do_GET

    def log_message(self, *a):
        pass


class SpeedTestStaysOnItsHost(unittest.TestCase):
    def test_a_redirect_to_another_host_is_not_followed(self):
        CountingHandler.hits = 0
        other = http.server.ThreadingHTTPServer(("127.0.0.1", 0), CountingHandler)
        RedirectHandler.other = f"http://127.0.0.1:{other.server_port}"
        main = http.server.ThreadingHTTPServer(("127.0.0.1", 0), RedirectHandler)
        for srv in (other, main):
            threading.Thread(target=srv.serve_forever, daemon=True).start()
            self.addCleanup(srv.server_close)
            self.addCleanup(srv.shutdown)
        res = troubleshoot.speed_test(f"http://127.0.0.1:{main.server_port}", seconds=0.5)
        self.assertEqual(CountingHandler.hits, 0)            # the other server was never contacted
        self.assertIsNone(res["down_mbps"])
        self.assertIsNone(res["up_mbps"])


class OwnerOnlyFiles(unittest.TestCase):
    """Reports and the history file are readable by their owner only."""

    def test_write_private_creates_an_owner_only_file(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "report.html"
            report.write_private(path, "héllo")
            self.assertEqual(mode(path), 0o600)
            self.assertEqual(path.read_text(encoding="utf-8"), "héllo")

    def test_write_private_tightens_a_file_that_was_already_there(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / "report.html"
            path.write_text("old")
            os.chmod(path, 0o644)
            report.write_private(path, "new")
            self.assertEqual(mode(path), 0o600)
            self.assertEqual(path.read_text(), "new")

    def test_history_file_is_owner_only_even_if_it_was_wider(self):
        with tempfile.TemporaryDirectory() as d:
            state = Path(d)
            history = state / "history.jsonl"
            history.write_text("")
            os.chmod(history, 0o644)
            with mock.patch.object(maintenance, "STATE", state), \
                    mock.patch.object(maintenance, "HISTORY_FILE", history):
                maintenance.record("other", "Test entry")
                self.assertEqual(mode(history), 0o600)
                self.assertEqual(maintenance.history(1)[0]["title"], "Test entry")
                fresh = state / "new-history.jsonl"
            with mock.patch.object(maintenance, "STATE", state), \
                    mock.patch.object(maintenance, "HISTORY_FILE", fresh):
                maintenance.record("other", "First entry")
                self.assertEqual(mode(fresh), 0o600)


if __name__ == "__main__":
    unittest.main()
