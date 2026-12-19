import errno
import os
import shlex
import stat
import subprocess
import unittest
from unittest import mock

from mintcare import space
from mintcare.widgets import _squarify
from tests.helpers import TempDirTest

MB = 1 << 20


class Duplicates(TempDirTest):
    def test_finds_identical_content_only(self):
        blob = os.urandom(2 * MB)
        a = self.write("a/one.bin", blob, mtime=1_000_000)
        b = self.write("b/two.bin", blob, mtime=2_000_000)
        self.write("c/same-size-different.bin", os.urandom(2 * MB))
        self.write("d/small.bin", b"x" * 100)               # below min size
        groups = space.duplicates([self.tmp], min_size=MB)
        self.assertEqual(len(groups), 1)
        g = groups[0]
        self.assertEqual([p for p, _m in g["files"]], [a, b])   # oldest first = kept
        self.assertEqual(g["wasted"], 2 * MB)

    def test_same_ends_different_middle(self):
        head, tail = os.urandom(70 * 1024), os.urandom(70 * 1024)
        self.write("x.bin", head + os.urandom(MB) + tail)
        self.write("y.bin", head + os.urandom(MB) + tail)
        self.assertEqual(space.duplicates([self.tmp], min_size=MB // 2), [])

    def test_hardlinks_are_not_duplicates(self):
        p = self.write("orig.bin", os.urandom(2 * MB))
        os.link(p, os.path.join(self.tmp, "link.bin"))
        self.assertEqual(space.duplicates([self.tmp], min_size=MB), [])

    def test_hidden_skipped_unless_asked(self):
        blob = os.urandom(2 * MB)
        self.write(".hidden/a.bin", blob)
        self.write("visible/b.bin", blob)
        self.assertEqual(space.duplicates([self.tmp], min_size=MB), [])
        self.assertEqual(len(space.duplicates([self.tmp], min_size=MB, include_hidden=True)), 1)

    def test_cancel(self):
        blob = os.urandom(2 * MB)
        self.write("a.bin", blob)
        self.write("b.bin", blob)
        self.assertEqual(space.duplicates([self.tmp], min_size=MB, cancel=lambda: True), [])


class Tree(TempDirTest):
    def test_sizes_and_find(self):
        self.write("big/file.bin", os.urandom(60 * MB))
        self.write("small/a.txt", b"hello")
        tree, big = space.scan_tree(self.tmp)
        self.assertEqual(tree.files, 2)
        self.assertGreaterEqual(tree.size, 60 * MB)
        self.assertEqual(tree.children[0].name, "big")
        self.assertEqual(len(big), 1)
        node = space.find(tree, os.path.join(self.tmp, "big"))
        self.assertIsNotNone(node)
        self.assertEqual(node.children[0].name, "file.bin")


class WalkLinks(TempDirTest):
    def test_a_link_to_a_folder_is_not_entered(self):
        self.write("real/inside.bin", b"x")
        link = os.path.join(self.tmp, "link")
        os.symlink(os.path.join(self.tmp, "real"), link)
        walked = [path for path, _dirs, _files in space._walk(self.tmp)]
        self.assertIn(os.path.join(self.tmp, "real"), walked)
        self.assertNotIn(link, walked)


class Treemap(unittest.TestCase):
    def test_squarify_fills_area_in_bounds(self):
        rects = _squarify([(v, i) for i, v in enumerate([50, 20, 10, 8, 5, 4, 2, 1])], 0, 0, 800, 300)
        self.assertEqual(len(rects), 8)
        self.assertAlmostEqual(sum(w * h for _x, _y, w, h, _p in rects), 800 * 300, delta=1)
        for x, y, w, h, _p in rects:
            self.assertGreaterEqual(x, -1e-6)
            self.assertGreaterEqual(y, -1e-6)
            self.assertLessEqual(x + w, 800 + 1e-6)
            self.assertLessEqual(y + h, 300 + 1e-6)

    def test_squarify_ignores_zero(self):
        self.assertEqual(_squarify([(0, "a")], 0, 0, 10, 10), [])


class OldDownloads(TempDirTest):
    def test_big_and_old_only(self):
        now = 1_000_000_000
        for name, size, age_days in (("old-big.iso", 20 << 20, 200), ("new-big.iso", 20 << 20, 5),
                                     ("old-small.txt", 1000, 200), (".hidden/old-big.bin", 20 << 20, 200)):
            p = os.path.join(self.tmp, name)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "wb") as f:
                f.truncate(size)                       # sparse: no real disk use
            t = now - age_days * 86400
            os.utime(p, (t, t))
        found = space.old_downloads(self.tmp, now=now)
        self.assertEqual([os.path.basename(p) for _s, p, _l in found], ["old-big.iso"])


class TimeshiftRestore(TempDirTest):
    def setUp(self):
        super().setUp()
        self.pin = self.write("timeshift-device", b"SERIAL-A\n")       # the trusted drive
        for patch in (mock.patch.object(space, "PIN_DIR", self.tmp),
                      mock.patch.object(space, "drive_serial", return_value="SERIAL-A")):
            patch.start()
            self.addCleanup(patch.stop)

    def snap_file(self, rel, mode=0o644):
        path = os.path.join(self.tmp, "snap1", "localhost", rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write("x")
        os.chmod(path, mode)
        return path

    def test_only_files_inside_the_snapshot(self):
        root = os.path.join(self.tmp, "snap1", "localhost")
        os.makedirs(os.path.join(root, "etc"))
        with open(os.path.join(root, "etc", "fstab"), "w") as f:
            f.write("x")
        os.symlink("/etc/passwd", os.path.join(root, "etc", "escape"))
        script = space.restore_file_script("snap1", [os.path.join(root, "etc", "fstab")], base=self.tmp)
        for flag in ("cp -a", "--archive", "--preserve=mode", "--preserve=all"):   # would keep owner and setuid
            self.assertNotIn(flag, script)
        self.assertIn("cp --no-preserve=ownership", script)                        # the copy belongs to root
        self.assertIn("--backup=numbered", script)
        self.assertIn(" /etc/fstab ", script)
        for bad in (os.path.join(root, "etc"), os.path.join(root, "etc", "escape"), "/etc/hosts"):
            with self.assertRaises(ValueError):
                space.restore_file_script("snap1", [bad], base=self.tmp)

    def test_refuses_setuid_and_setgid_files(self):
        for name, bit in (("suid", stat.S_ISUID), ("sgid", stat.S_ISGID)):
            path = self.snap_file(f"usr/bin/{name}", 0o755 | bit)
            with self.assertRaises(ValueError):
                space.restore_file_script("snap1", [path], base=self.tmp)

    def test_refuses_files_with_file_capabilities(self):
        path = self.snap_file("usr/bin/ping", 0o755)
        with mock.patch.object(os, "getxattr", return_value=b"\x01\x00\x00\x02"):
            with self.assertRaises(ValueError):
                space.restore_file_script("snap1", [path], base=self.tmp)
        with mock.patch.object(os, "getxattr", side_effect=OSError(errno.EACCES, "denied")):
            with self.assertRaises(ValueError):          # an unexpected error refuses too
                space.restore_file_script("snap1", [path], base=self.tmp)

    def test_refuses_a_drive_with_another_serial(self):
        """Same filesystem UUID, different disk: the serial no longer matches the pin."""
        with mock.patch.object(space, "drive_serial", return_value="SERIAL-B"):
            with self.assertRaisesRegex(ValueError, "isn't the one you trusted"):
                space.restore_file_script("snap1", [self.snap_file("etc/fstab")], base=self.tmp)

    def test_pinned_drive_is_allowed(self):
        script = space.restore_file_script("snap1", [self.snap_file("etc/fstab")], base=self.tmp)
        self.assertIn("pin_ok || {", script)                # the pin is checked again before each copy

    def test_a_link_above_the_destination_stops_the_copy(self):
        """A link planted in the live system after the snapshot was checked must not send the root copy elsewhere."""
        real = os.path.join(self.tmp, "real")
        os.makedirs(real)
        os.symlink(real, os.path.join(self.tmp, "link"))
        for folder, allowed in (("link", False), ("real", True)):
            dest = os.path.join(self.tmp, folder, "sub", "tool")
            args = " ".join(shlex.quote(d) for d in space._folders_above(dest))
            rc = subprocess.run(["sh", "-c", f"{space.NOLINKS_FN}; nolinks {args}"]).returncode
            self.assertEqual(rc == 0, allowed, dest)

    def test_a_link_at_the_destination_is_moved_aside_not_written_through(self):
        """cp --backup renames the link itself, so a file the link points at is never overwritten."""
        victim = os.path.join(self.tmp, "victim")
        with open(victim, "w") as f:
            f.write("original")
        src = os.path.join(self.tmp, "src")
        with open(src, "w") as f:
            f.write("restored")
        dest = os.path.join(self.tmp, "dest")
        os.symlink(victim, dest)
        subprocess.run(["cp", "--no-preserve=ownership", "--backup=numbered", "--", src, dest], check=True)
        with open(victim) as f:
            self.assertEqual(f.read(), "original")
        self.assertFalse(os.path.islink(dest))
        self.assertTrue(os.path.islink(dest + ".~1~"))

    def test_the_script_checks_for_links_before_each_copy(self):
        script = space.restore_file_script("snap1", [self.snap_file("etc/fstab")], base=self.tmp)
        self.assertIn(space.NOLINKS_FN, script)
        self.assertIn("nolinks ", script)

    def test_refuses_until_a_drive_is_pinned(self):
        os.remove(self.pin)
        with self.assertRaisesRegex(ValueError, "No backup drive is trusted yet"):
            space.restore_file_script("snap1", [self.snap_file("etc/fstab")], base=self.tmp)

    def test_copy_drops_setuid_and_keeps_rwx(self):
        path = self.snap_file("usr/bin/tool", 0o755)
        cp = shlex.split(space.restore_file_script("snap1", [path], base=self.tmp).split(" && ")[1])
        os.chmod(path, 0o4755)                        # the snapshot file turns setuid after the check
        dest = os.path.join(self.tmp, "out", "tool")
        os.makedirs(os.path.dirname(dest))
        subprocess.run(cp[:-1] + [dest], check=True)  # the script's own cp, aimed at a temp path
        mode = os.stat(dest).st_mode
        self.assertFalse(mode & (stat.S_ISUID | stat.S_ISGID))
        self.assertTrue(mode & stat.S_IRUSR and mode & stat.S_IWUSR and mode & stat.S_IXUSR)


class PinnedDrive(TempDirTest):
    def test_trust_writes_the_serial_verbatim(self):
        serial = "A'B $(touch injected)"                  # quoting must hold for hostile values
        with mock.patch.object(space, "PIN_DIR", self.tmp):
            subprocess.run(["sh", "-c", space.trust_script(serial)], cwd=self.tmp, check=True)
        with open(os.path.join(self.tmp, space.PIN_NAME)) as f:
            self.assertEqual(f.read(), serial + "\n")
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "injected")))

    def test_empty_serial_cannot_be_trusted(self):
        with self.assertRaises(ValueError):
            space.trust_script("  ")

    def test_serial_comes_from_the_first_disk_up_the_chain(self):
        with mock.patch.object(space, "out", side_effect=["/dev/mapper/crypt", "\nSERIAL-X\n"]):
            self.assertEqual(space.drive_serial("/mnt/x"), "SERIAL-X")


@unittest.skipUnless(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"), "needs a display")
class ReducedMotion(unittest.TestCase):
    def test_gauge_jumps_when_animations_are_off(self):
        from gi.repository import Gtk
        from mintcare.widgets import RingGauge
        settings = Gtk.Settings.get_default()
        was = settings.props.gtk_enable_animations
        try:
            settings.props.gtk_enable_animations = False
            g = RingGauge()
            g.set_value(70)
            self.assertEqual(g.shown, 70)
            settings.props.gtk_enable_animations = True
            g.set_value(20)
            self.assertEqual(g.shown, 70)          # animating: still on its way down
        finally:
            settings.props.gtk_enable_animations = was


if __name__ == "__main__":
    unittest.main()


class FileKinds(unittest.TestCase):
    def test_kinds_from_extension(self):
        from mintcare import space
        self.assertEqual(space.file_kind("/home/x/Holiday.MP4"), "video")
        self.assertEqual(space.file_kind("/home/x/ubuntu.iso"), "disk")
        self.assertEqual(space.file_kind("/home/x/backup.tar.gz"), "archive")
        self.assertEqual(space.file_kind("/home/x/notes.bin"), "other")
