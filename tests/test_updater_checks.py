"""The updater's own checks: a declared size can't raise the download cap, and the root step checks the package
(name, architecture, version, no downgrade) before apt installs it. No network and nothing is installed here."""
import unittest
from unittest import mock

from mintcare import selfupdate


class DownloadCap(unittest.TestCase):
    def test_a_release_that_declares_a_huge_size_is_refused(self):
        response = mock.MagicMock()
        response.__enter__.return_value.headers = {}
        response.__enter__.return_value.read.return_value = b""
        info = {"asset": "https://example.invalid/mintcare.deb", "size": 10 << 30, "sha256": "a" * 64}
        with mock.patch.object(selfupdate.urllib.request, "urlopen", return_value=response):
            with self.assertRaises(RuntimeError):
                selfupdate.download(info)


class InstallCheck(unittest.TestCase):
    def body(self):
        return selfupdate.install_step(b"x", "a" * 64, "1.13.2")[2]

    def test_the_package_name_architecture_and_version_are_checked(self):
        body = self.body()
        self.assertIn('dpkg-deb -f "$d/mintcare.deb" Package', body)
        self.assertIn('dpkg-deb -f "$d/mintcare.deb" Architecture', body)
        self.assertIn("= 1.13.2 ]", body)

    def test_a_downgrade_is_refused_before_apt_runs(self):
        body = self.body()
        self.assertIn("dpkg --compare-versions 1.13.2 lt", body)
        self.assertLess(body.index("dpkg --compare-versions"), body.index("apt-get install"))


if __name__ == "__main__":
    unittest.main()
