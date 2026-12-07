import time
import unittest
from unittest.mock import patch

from mintcare import report


class BundleLogs(unittest.TestCase):
    def test_addresses_are_removed_from_log_text(self):
        text = "IN=enp4s0 MAC=01:00:5e:00:00:01:60:8d:26:d9:d7:14:08:00 SRC=192.168.1.254 DST=224.0.0.1"
        clean = report._scrub(text, True)
        self.assertNotIn("192.168", clean)
        self.assertNotIn("01:00:5e", clean)
        self.assertIn("[ip]", clean)
        self.assertIn("[mac]", clean)

    def test_long_word_run_is_scrubbed_quickly(self):
        # Quadratic before the \b anchor: about 2.7 s for this 40 KB line.
        start = time.monotonic()
        report._scrub("ab12" * 10000, True)
        self.assertLess(time.monotonic() - start, 1.0)

    def test_url_credentials_are_removed_after_a_word_run(self):
        clean = report._scrub("ab12" * 100 + "://user:secret@example.com/repo", True)
        self.assertNotIn("secret", clean)
        self.assertIn("://example.com/repo", clean)

    def test_ipv6_addresses_are_removed_but_clock_times_are_kept(self):
        clean = report._scrub("sshd: from 2001:db8::1 port 22, loopback ::1, at 10:23:45", True)
        self.assertNotIn("2001:db8", clean)
        self.assertNotIn("::1", clean)
        self.assertIn("10:23:45", clean)

    def test_dash_form_mac_addresses_are_removed(self):
        clean = report._scrub("Exec=/usr/bin/x --device aa-bb-cc-dd-ee-ff", True)
        self.assertNotIn("aa-bb-cc", clean)
        self.assertIn("[mac]", clean)

    def test_scheme_less_credentials_are_removed(self):
        clean = report._scrub("restic failed: sftp:backupuser@nas.local:/srv/backup", True)
        self.assertNotIn("backupuser", clean)
        self.assertIn("nas.local", clean)

    def test_other_accounts_names_and_home_folders_are_removed(self):
        with patch.object(report, "_local_users", return_value=["alice"]):
            clean = report._scrub("sshd: Accepted for alice from 10.0.0.5; opened /home/alice/notes", True)
        self.assertNotIn("alice", clean)
        self.assertNotIn("/home/", clean)
        self.assertIn("user", clean)


if __name__ == "__main__":
    unittest.main()
