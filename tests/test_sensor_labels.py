"""Temperature sensors are named by what they measure, so a board with many of them stays readable."""
import glob as _glob
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from mintcare import hardware


def chip(root, n, name, temps):
    """Write one fake hwmon chip. temps is a list of (label, millidegrees)."""
    d = Path(root, f"hwmon{n}")
    d.mkdir()
    (d / "name").write_text(name + "\n")
    for i, (label, milli) in enumerate(temps, 1):
        (d / f"temp{i}_input").write_text(f"{milli}\n")
        if label:
            (d / f"temp{i}_label").write_text(label + "\n")


def inputs(root, n, kind, items):
    """Add fan or voltage inputs to an existing fake chip. items is a list of (label, value)."""
    d = Path(root, f"hwmon{n}")
    for i, (label, value) in enumerate(items, 1):
        (d / f"{kind}{i}_input").write_text(f"{value}\n")
        if label:
            (d / f"{kind}{i}_label").write_text(label + "\n")


def on_fake_hwmon(root, call):
    real = _glob.glob
    redirect = lambda pat: real(pat.replace("/sys/class/hwmon", str(root)))
    with mock.patch.object(hardware, "glob", redirect), \
            mock.patch.object(hardware, "_pci_gpu_name", return_value="AMD Radeon Vega Series"):
        return call()


def labels(root):
    return {s["label"]: s for s in on_fake_hwmon(root, lambda: hardware.sensors(with_gpu=False))}


class SensorLabels(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name

    def test_board_sensors_use_the_boards_own_names(self):
        chip(self.root, 1, "asus_wmi_sensors", [("Chipset Temperature", 45000),
                                                ("CPU Socket Temperature", 36000),
                                                ("Motherboard Temperature", 34000)])
        found = labels(self.root)
        self.assertEqual(set(found), {"Chipset", "CPU Socket", "Motherboard"})

    def test_unread_and_unplugged_sensors_are_hidden(self):
        chip(self.root, 1, "asus_wmi_sensors", [("CPU VRM Temperature", 0),
                                                ("Tsensor 1 Temperature", 216000),
                                                ("Chipset Temperature", 45000)])
        self.assertEqual(set(labels(self.root)), {"Chipset"})

    def test_boards_cpu_sensor_is_dropped_when_the_cpu_has_its_own(self):
        chip(self.root, 1, "k10temp", [("Tctl", 45000)])
        chip(self.root, 2, "asus_wmi_sensors", [("CPU Temperature", 45000)])
        found = labels(self.root)
        self.assertEqual(set(found), {"CPU · Tctl"})

    def test_boards_cpu_sensor_is_used_when_nothing_else_reports_the_cpu(self):
        chip(self.root, 2, "asus_wmi_sensors", [("CPU Temperature", 45000)])
        found = labels(self.root)
        self.assertEqual(found["CPU"]["group"], "cpu")

    def test_amd_graphics_are_named_by_the_card(self):
        chip(self.root, 4, "amdgpu", [("edge", 37000)])
        found = labels(self.root)
        self.assertEqual(set(found), {"GPU · AMD Radeon Vega Series"})
        self.assertEqual(found["GPU · AMD Radeon Vega Series"]["group"], "gpu")


class FansAndVoltages(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = self.tmp.name

    def test_only_spinning_fans_are_listed_by_their_names(self):
        chip(self.root, 1, "asus_wmi_sensors", [])
        inputs(self.root, 1, "fan", [("CPU Fan", 1161), ("Chassis Fan 1", 0), ("AIO Pump", 0)])
        self.assertEqual(on_fake_hwmon(self.root, hardware.fans), [{"label": "CPU Fan", "rpm": 1161}])

    def test_an_unnamed_fan_is_named_after_its_chip(self):
        chip(self.root, 1, "amdgpu", [])
        inputs(self.root, 1, "fan", [("", 900)])
        self.assertEqual(on_fake_hwmon(self.root, hardware.fans), [{"label": "amdgpu fan 1", "rpm": 900}])

    def test_voltages_drop_the_word_voltage_and_convert_millivolts(self):
        chip(self.root, 1, "asus_wmi_sensors", [])
        inputs(self.root, 1, "in", [("+5V Voltage", 5014), ("SB 1.05V Voltage", 1041)])
        self.assertEqual(on_fake_hwmon(self.root, hardware.voltages),
                         [{"label": "+5V", "volts": 5.014}, {"label": "SB 1.05V", "volts": 1.041}])

    def test_zero_unnamed_and_graphics_voltages_are_left_out(self):
        chip(self.root, 1, "asus_wmi_sensors", [])
        inputs(self.root, 1, "in", [("CPU SOC Voltage", 0), ("", 3300)])
        chip(self.root, 2, "amdgpu", [])
        inputs(self.root, 2, "in", [("vddgfx", 900)])
        self.assertEqual(on_fake_hwmon(self.root, hardware.voltages), [])


if __name__ == "__main__":
    unittest.main()
