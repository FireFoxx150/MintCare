import unittest

from mintcare import startup_list


def app(name, enabled=True, essential=False, origin="system", delay=0, exec_="/usr/bin/app"):
    return {"name": name, "enabled": enabled, "essential": essential, "origin": origin, "delay": delay,
            "exec": exec_}


def unit(name, secs, critical=False, enabled=True):
    return {"unit": name, "secs": secs, "critical": critical, "enabled": enabled}


class StartupList(unittest.TestCase):
    """The Startup page exported as plain text."""

    def test_boot_timings_slowest_services_and_apps_are_listed(self):
        text = startup_list.render(
            {"total": 20.0, "firmware": 4.0, "kernel": 2.0, "userspace": 14.0},
            [unit("NetworkManager-wait-online.service", 4.21, critical=True),
             unit("cups.service", 0.5, enabled=False)],
            [app("Dropbox", delay=30, origin="user", exec_="/home/alice/bin/dropbox"),
             app("Old tool", enabled=False),
             app("GNOME Keyring", essential=True)],
            "2026-12-03 23:00")
        self.assertIn("Last boot: 20.0 s (Firmware 4.0 s, Kernel 2.0 s, Services 14.0 s)", text)
        self.assertIn("  4.21 s  NetworkManager-wait-online.service (blocks boot)", text)
        self.assertIn("  0.50 s  cups.service (disabled)", text)
        self.assertIn("Startup applications (1 of 2 on)", text)
        self.assertIn("  Dropbox: on (added by you, starts 30 s after login)", text)
        self.assertIn("      /home/alice/bin/dropbox", text)
        self.assertIn("  Old tool: off", text)
        self.assertIn("Desktop components (1, locked)", text)
        self.assertIn("  GNOME Keyring: on", text)
        self.assertTrue(text.endswith("\n"))

    def test_scrub_is_applied_to_the_whole_text(self):
        text = startup_list.render({}, [], [app("Dropbox", exec_="/home/alice/bin/dropbox")], "now",
                                   scrub=lambda t: t.replace("/home/alice", "~"))
        self.assertIn("~/bin/dropbox", text)
        self.assertNotIn("/home/alice", text)

    def test_no_boot_data_leaves_out_the_boot_sections(self):
        text = startup_list.render({}, [], [], "now")
        self.assertNotIn("Last boot", text)
        self.assertNotIn("Slowest to start", text)
        self.assertIn("Startup applications (0 of 0 on)", text)


if __name__ == "__main__":
    unittest.main()
