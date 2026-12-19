"""Pending driver changes from `ubuntu-drivers devices` output. dpkg is stubbed."""
import unittest
from unittest import mock

from mintcare import drivers

DEVICES = """== /sys/devices/pci0000:00/0000:00:01.1/0000:01:00.0 ==
modalias : pci:v000010DEd00002504
vendor   : NVIDIA Corporation
model    : GA106 [GeForce RTX 3060]
driver   : nvidia-driver-595-open - distro non-free
driver   : nvidia-driver-580 - distro non-free recommended
driver   : xserver-xorg-video-nouveau - distro free builtin

== /sys/devices/pci0000:00/0000:00:1f.6 ==
model    : Ethernet Controller
driver   : r8168 - third-party free
"""


class Parse(unittest.TestCase):
    def test_only_the_recommended_driver_of_each_device_is_read(self):
        self.assertEqual(drivers.parse(DEVICES),
                         [("GA106 [GeForce RTX 3060]", "nvidia-driver-580")])

    def test_a_device_with_no_recommendation_adds_nothing(self):
        self.assertEqual(drivers.parse("== x ==\nmodel : Card\ndriver : r8168 - free\n"), [])


class Pending(unittest.TestCase):
    def test_a_recommended_driver_that_is_not_installed_is_pending(self):
        with mock.patch.object(drivers, "installed", return_value=False):
            self.assertEqual(drivers.pending(DEVICES), [("GA106 [GeForce RTX 3060]", "nvidia-driver-580")])

    def test_an_installed_recommended_driver_is_not_pending(self):
        with mock.patch.object(drivers, "installed", return_value=True):
            self.assertEqual(drivers.pending(DEVICES), [])

    def test_a_driver_name_that_is_not_a_package_name_is_ignored(self):
        text = "== x ==\nmodel : Card\ndriver   : bad;name - distro non-free recommended\n"
        with mock.patch.object(drivers, "installed", return_value=False) as inst:
            self.assertEqual(drivers.pending(text), [])
            inst.assert_not_called()


if __name__ == "__main__":
    unittest.main()
