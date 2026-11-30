"""Regression test: a second method with the same name in the window class (or one of its page mixins)
silently replaces the first one, so every name must be defined once across them. Reads the files as text;
no display needed."""

import ast
import collections
import os
import pathlib
import unittest

PKG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "mintcare")
CLASSES = {"gui.py": "MintCareWindow", "gui_space.py": "SpacePage", "gui_clean.py": "CleanPage",
           "gui_backup.py": "BackupPage", "gui_maintenance.py": "MaintenancePage",
           "gui_hardware.py": "HardwarePage", "gui_security.py": "SecurityPage",
           "gui_troubleshoot.py": "TroubleshootPage", "gui_startup.py": "StartupPage",
           "gui_packages.py": "PackagesPage", "gui_processes.py": "ProcessesPage",
           "gui_flatpak.py": "FlatpakPage",
           "gui_software.py": "SoftwarePage",
           "gui_optimise.py": "OptimisePage",
           "gui_diagnose.py": "DiagnosePage",
           "gui_dashboard.py": "DashboardPage",
           "gui_log.py": "LogPage"}


class WindowMethodNames(unittest.TestCase):
    def test_every_method_name_is_defined_once(self):
        names = []
        for file, cls in CLASSES.items():
            tree = ast.parse(pathlib.Path(PKG, file).read_text(encoding="utf-8"))
            node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls)
            names += [n.name for n in node.body if isinstance(n, ast.FunctionDef)]
        repeated = sorted(k for k, v in collections.Counter(names).items() if v > 1)
        self.assertEqual(repeated, [])

    def test_every_sidebar_page_has_a_build_method(self):
        """The window builds each page by calling _build_<key> for every key in NAV."""
        gui = pathlib.Path(PKG, "gui.py").read_text(encoding="utf-8")
        nav = next(n for n in ast.parse(gui).body
                   if isinstance(n, ast.Assign) and any(getattr(t, "id", "") == "NAV" for t in n.targets))
        keys = [elt.elts[0].value for elt in nav.value.elts]
        names = set()
        for file, cls in CLASSES.items():
            tree = ast.parse(pathlib.Path(PKG, file).read_text(encoding="utf-8"))
            node = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == cls)
            names |= {n.name for n in node.body if isinstance(n, ast.FunctionDef)}
        self.assertEqual([k for k in keys if f"_build_{k}" not in names], [])
        self.assertEqual(len(keys), len(set(keys)))


if __name__ == "__main__":
    unittest.main()
