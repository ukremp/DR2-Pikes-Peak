"""plugin_src/redirect.h: which files a gravel run loads from the gravel copies, and when a run is gravel."""
import os
import pathlib
import subprocess
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
SRC_DIR = HERE.parent / "source"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))
import paths  # noqa: E402
import gravel  # noqa: E402

CLANG = paths.ROOT / "work" / "toolchain" / "llvm-mingw-20261020-ucrt-x86_64" / "bin" / "x86_64-w64-mingw32-clang.exe"
PP = "tracks/locations/usa/pikes_peak/"


@unittest.skipUnless(CLANG.is_file(), "needs the project's llvm-mingw toolchain (work/toolchain)")
class RedirectTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.exe = pathlib.Path(cls.tmp.name) / "redirect_harness.exe"
        env = dict(os.environ, TMP=cls.tmp.name, TEMP=cls.tmp.name)
        subprocess.run([str(CLANG), "-O2", "-Wall", "-Werror", "-o", str(cls.exe), str(HERE / "redirect_harness.c")],
                       check=True, env=env)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_h(self, *args):
        return subprocess.run([str(self.exe), *map(str, args)], check=True, capture_output=True,
                              text=True).stdout.strip()

    def test_redirect_listed(self):
        self.assertEqual(self.run_h("path", 1, PP + "route_2/track.jpk"), PP + "gravel/route_2/track.jpk")
        for rel in gravel.REDIRECTED:
            self.assertEqual(self.run_h("path", 1, PP + rel), gravel.GRAVEL_PREFIX + rel)

    def test_redirect_off_for_tarmac(self):
        for rel in gravel.REDIRECTED:
            self.assertEqual(self.run_h("path", 0, PP + rel), "-")

    def test_redirect_only_listed_files(self):
        for p in (PP + "route_2/trees.bin", "tracks/locations/usa/usa_rally_01/route_2/track.jpk",
                  PP + "gravel/route_2/track.jpk", PP + "route_2/track.jpk.bak", "x" + PP + "route_2/track.jpk",
                  PP + "route_6/track.jpk"):
            self.assertEqual(self.run_h("path", 1, p), "-", p)

    def test_road_index_fallback(self):
        for args, want in (((0, 1, 1), "0"), ((1, 2, 1), "0"), ((1, -1, 1), "0"), ((1, 1, 0), "0"),
                           ((1, 1, 1), "1"), ((1, 0, 1), "0")):
            self.assertEqual(self.run_h("road", *args), want, args)

    def test_overlay_reload(self):
        # location mounted, overlay mounted, gravel wanted -> remount the location
        for args, want in (((1, 1, 0), "1"), ((1, 0, 1), "1"), ((1, 1, 1), "0"), ((1, 0, 0), "0"),
                           ((0, 0, 1), "0"), ((0, 0, 0), "0"), ((0, 1, 0), "0")):
            self.assertEqual(self.run_h("reload", *args), want, args)

    def test_pop_overlay_first(self):
        # top of the archive stack, the overlay, the archive the game expects to pop (0 = whatever is on top)
        for args, want in (((5, 5, 0), "1"), ((5, 5, 7), "1"), ((5, 5, 5), "0"), ((6, 5, 0), "0"),
                           ((5, 0, 0), "0"), ((0, 0, 0), "0")):
            self.assertEqual(self.run_h("popfirst", *args), want, args)


if __name__ == "__main__":
    unittest.main()
