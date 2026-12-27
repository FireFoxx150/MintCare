"""A removal is refused when apt's simulated list would take a system package, even one that came in only
as a dependency of the package the user picked."""
import unittest

from mintcare import packages


class ProtectedAmong(unittest.TestCase):
    PK = {
        "gimp": {"essential": False, "priority": "optional"},
        "libgimp2.0": {"essential": False, "priority": "optional"},
        "cinnamon-common": {"essential": False, "priority": "optional"},
        "python3-gi": {"essential": False, "priority": "optional"},
        "libc6": {"essential": False, "priority": "required"},
    }

    def test_an_ordinary_dependency_does_not_block(self):
        self.assertEqual(packages.protected_among(["gimp", "libgimp2.0"], self.PK), [])

    def test_a_system_dependency_is_named(self):
        self.assertEqual(packages.protected_among(["gimp", "python3-gi", "libc6"], self.PK),
                         ["python3-gi", "libc6"])

    def test_a_companion_of_an_ordinary_app_does_not_block(self):
        pk = {n: {"essential": False, "priority": "optional"} for n in ("firefox", "mintchat", "python3-uno")}
        self.assertEqual(packages.protected_among(list(pk), pk), [])

    def test_names_not_installed_are_ignored(self):
        self.assertEqual(packages.protected_among(["not-installed"], self.PK), [])


if __name__ == "__main__":
    unittest.main()
