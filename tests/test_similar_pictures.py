"""Similar pictures: the hashing and grouping logic on synthetic grids, and an end-to-end run on real PNG files
with rotated and mirrored copies. Nothing here touches the real system: the pictures are made in a temp folder."""

import os
import random
import tempfile
import unittest
from pathlib import Path

from mintcare import pictures

try:
    import gi
    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf, GLib
    HAVE_GDK = True
except (ImportError, ValueError):
    HAVE_GDK = False


def random_grid(seed, n=32):
    rnd = random.Random(seed)
    return [[rnd.randrange(256) for _x in range(n)] for _y in range(n)]


class Orientations(unittest.TestCase):
    def test_eight_orientations_and_the_first_is_the_original(self):
        g = random_grid(1)
        orients = pictures.orientations(g)
        self.assertEqual(len(orients), 8)
        self.assertEqual(orients[0], g)
        self.assertEqual(len({tuple(map(tuple, o)) for o in orients}), 8)

    def test_four_quarter_turns_return_to_the_start(self):
        g = random_grid(2)
        turned = g
        for _i in range(4):
            turned = pictures._rotate(turned)
        self.assertEqual(turned, g)


class Hashing(unittest.TestCase):
    def test_dhash_is_a_64_bit_value(self):
        h = pictures.dhash(random_grid(3))
        self.assertTrue(0 <= h < (1 << 64))

    def test_identical_pictures_have_identical_signatures(self):
        self.assertEqual(pictures.signature(random_grid(4)), pictures.signature(random_grid(4)))

    def test_grey_rows_reads_rgb_bytes(self):
        data = bytes([255, 255, 255, 0, 0, 0,  0, 0, 0, 255, 255, 255])   # 2 x 2, RGB, rowstride 6
        rows = pictures.grey_rows(data, 2, 2, 6, 3)
        self.assertEqual(rows, [[255, 0], [0, 255]])


class Grouping(unittest.TestCase):
    def test_rotated_and_mirrored_copies_group_together(self):
        g = random_grid(5)
        copies = pictures.orientations(g)
        items = [("original", pictures.signature(g)),
                 ("quarter", pictures.signature(copies[1])),
                 ("half", pictures.signature(copies[2])),
                 ("mirrored", pictures.signature(copies[4]))]
        groups = pictures.group_similar(items)
        self.assertEqual(len(groups), 1)
        self.assertEqual(sorted(groups[0]), ["half", "mirrored", "original", "quarter"])

    def test_unrelated_pictures_are_not_grouped(self):
        items = [("a", pictures.signature(random_grid(6))), ("b", pictures.signature(random_grid(7)))]
        self.assertEqual(pictures.group_similar(items), [])

    def test_a_pair_at_the_threshold_is_found_even_when_its_bits_are_spread_across_bands(self):
        # six differing bits, one in each of six bands: the band index must still offer this pair
        mask = sum(1 << b for b in (0, 9, 18, 27, 36, 45))
        items = [("a", [0x1234567890ABCDEF] * 8), ("b", [0x1234567890ABCDEF ^ mask])]
        self.assertEqual(pictures.distance(0x1234567890ABCDEF, 0x1234567890ABCDEF ^ mask), 6)
        self.assertEqual(len(pictures.group_similar(items)), 1)

    def test_a_pair_just_past_the_threshold_is_not_grouped(self):
        mask = sum(1 << b for b in (0, 9, 18, 27, 36, 45, 54))
        items = [("a", [0x1234567890ABCDEF] * 8), ("b", [0x1234567890ABCDEF ^ mask])]
        self.assertEqual(pictures.group_similar(items), [])


@unittest.skipUnless(HAVE_GDK, "needs GdkPixbuf")
class EndToEnd(unittest.TestCase):
    def test_a_folder_with_a_copy_turned_and_mirrored_gives_one_group(self):
        size = 64
        rnd = random.Random(8)
        base = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes(bytes(rnd.randrange(256) for _i in range(size * size * 3))),
                                               GdkPixbuf.Colorspace.RGB, False, 8, size, size, size * 3)
        rnd = random.Random(9)
        unrelated = GdkPixbuf.Pixbuf.new_from_bytes(GLib.Bytes(bytes(rnd.randrange(256) for _i in range(size * size * 3))),
                                                    GdkPixbuf.Colorspace.RGB, False, 8, size, size, size * 3)
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            base.savev(str(folder / "photo.png"), "png", [], [])
            base.rotate_simple(GdkPixbuf.PixbufRotation.CLOCKWISE).savev(str(folder / "photo-turned.png"), "png", [], [])
            base.flip(True).savev(str(folder / "photo-mirror.png"), "png", [], [])
            unrelated.savev(str(folder / "other.png"), "png", [], [])
            groups = pictures.similar_pictures([tmp], min_size=0)
            self.assertEqual(len(groups), 1)
            paths = [p for p, _m in groups[0]["files"]]
            self.assertEqual(sorted(Path(p).name for p in paths), ["photo-mirror.png", "photo-turned.png", "photo.png"])
            sizes = [os.path.getsize(p) for p in paths]
            self.assertEqual(groups[0]["wasted"], sum(sizes) - max(sizes))

if __name__ == "__main__":
    unittest.main()
