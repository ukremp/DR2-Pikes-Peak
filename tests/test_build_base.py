"""source/build_base.py: the base stage archive (pikes/base/usa__pikes_peak.nefs) built from stock game files.

The golden test builds base from scratch (a few minutes, peak 11 GB under the scratch root) and compares it entry by
entry with the owner's pikes/base. Scratch root: $PIKES_SCRATCH, else the system temp folder. PIKES_SKIP_SLOW=1
skips it (the fast tests still run).
"""
import contextlib
import io
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
POC = HERE.parent
SRC_DIR = POC / "source"
for p in (SRC_DIR, SRC_DIR / "tools"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
import paths  # noqa: E402

OWNER_BASE = POC / "pikes" / "base" / "usa__pikes_peak.nefs"     # read only: the frozen reference
SLOW = os.environ.get("PIKES_SKIP_SLOW") == "1"


def games():
    try:
        dr1, dr2 = paths.DR1, paths.DR2
    except SystemExit:
        return None, None
    if (dr1 / "drt.exe").is_file() and (dr2 / "dirtrally2.exe").is_file():
        return dr1, dr2
    return None, None


DR1, DR2 = games()


class StepsTest(unittest.TestCase):
    def test_ordered_steps(self):
        import build_base
        self.assertEqual([s[0] for s in build_base.STEPS], ["cache", "convert", "pack", "location"])
        for name, script, args in build_base.STEPS:
            with self.subTest(step=name):
                self.assertIsInstance(script, pathlib.Path)
                self.assertTrue(script.is_file(), script)
                self.assertEqual(script.parent, SRC_DIR)
                self.assertIsInstance(args, list)
                for a in args:
                    self.assertIsInstance(a, str)
                    self.assertFalse(os.path.isabs(a), a)      # steps run with cwd = ROOT

    def test_cache_step_extracts_only_the_cache_entries(self):
        import build_base
        import extract_inputs
        name, script, args = build_base.STEPS[0]
        self.assertEqual(script.name, "extract_inputs.py")
        picked = [e["out"] for e in extract_inputs.load() if extract_inputs.selected(e, set(args))]
        self.assertEqual(sorted(picked), ["cache/dr1_tracksplit.pssg", "cache/dr2_shaderpack.pssg",
                                          "cache/dr2_tracksplit.pssg"])


class CleanWorkTest(unittest.TestCase):
    def test_removes_only_work_base(self):
        import build_base
        with tempfile.TemporaryDirectory() as t:
            root = pathlib.Path(t)
            (root / "work" / "base" / "stage" / "route_0").mkdir(parents=True)
            (root / "work" / "base" / "stage" / "route_0" / "track.jpk").write_bytes(b"x")
            (root / "work" / "grass").mkdir(parents=True)
            (root / "cache").mkdir()
            build_base.clean_work(root)
            self.assertFalse((root / "work" / "base").exists())
            self.assertTrue((root / "work" / "grass").is_dir())
            self.assertTrue((root / "cache").is_dir())

    def test_missing_work_is_fine(self):
        import build_base
        with tempfile.TemporaryDirectory() as t:
            build_base.clean_work(pathlib.Path(t))


class MainTest(unittest.TestCase):
    """main() with the steps stubbed: order, clean-up, exit codes."""

    def run_main(self, side_effect, argv=()):
        import build_base
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        work = pathlib.Path(t.name) / "work" / "base"
        work.mkdir(parents=True)
        with mock.patch.dict(os.environ, {"PIKES_ROOT": t.name}), \
                mock.patch.object(paths, "run_step", side_effect=side_effect) as run, \
                contextlib.redirect_stdout(io.StringIO()):
            code = build_base.main(list(argv))
        return code, run, work

    def test_runs_steps_in_order_and_removes_work(self):
        import build_base
        code, run, work = self.run_main(lambda *a: "")
        self.assertEqual(code, 0)
        self.assertEqual([c.args for c in run.call_args_list], [(s, *a) for _, s, a in build_base.STEPS])
        self.assertFalse(work.exists())

    def test_keep_work(self):
        code, run, work = self.run_main(lambda *a: "", ["--keep-work"])
        self.assertEqual(code, 0)
        self.assertTrue(work.is_dir())

    def test_failed_step_stops_and_keeps_work(self):
        code, run, work = self.run_main(paths.StepFailed("convert.py", 1, "boom"))
        self.assertEqual(code, 1)
        self.assertEqual(run.call_count, 1)
        self.assertTrue(work.is_dir())

    def test_input_mismatch_is_exit_2(self):
        code, run, work = self.run_main(paths.StepFailed("extract_inputs.py", 2, "input mismatch"))
        self.assertEqual(code, 2)

    def test_unknown_argument(self):
        code, run, work = self.run_main(lambda *a: "", ["--bogus"])
        self.assertEqual((code, run.call_count), (2, 0))


@unittest.skipUnless(DR2, "DiRT Rally 2.0 folder not configured")
class RenameTest(unittest.TestCase):
    def test_location_paths(self):
        import build_pikes_location as bpl
        self.assertEqual(bpl.rename("tracks/locations/usa/usa_rally_01/route_2/track.jpk"),
                         "tracks/locations/usa/pikes_peak/route_2/track.jpk")
        self.assertEqual(bpl.rename("tracks/locations/usa/usa_rally_01/route_3/usa_rally_01_codriver_1_pro_3_data.xml"),
                         "tracks/locations/usa/pikes_peak/route_3/pikes_peak_codriver_1_pro_3_data.xml")
        self.assertEqual(bpl.rename("locations/mounted/usa__usa_rally_01"), "locations/mounted/usa__pikes_peak")
        # bank file names keep New England's name: their Wwise ids are name-based
        self.assertEqual(bpl.rename("tracks/locations/usa/usa_rally_01/banks/enUS/d_cd_usa_rally_01_fwd.bnk"),
                         "tracks/locations/usa/pikes_peak/banks/enUS/d_cd_usa_rally_01_fwd.bnk")

    def test_default_paths_are_under_root(self):
        import build_pikes_location as bpl
        src, out = bpl.default_paths(pathlib.Path("R"))
        self.assertEqual(src, pathlib.Path("R") / "work" / "base" / "output" / "usa__usa_rally_01.nefs")
        self.assertEqual(out, pathlib.Path("R") / "pikes" / "base" / "usa__pikes_peak.nefs")


@unittest.skipIf(SLOW, "PIKES_SKIP_SLOW=1")
@unittest.skipUnless(DR1 and DR2 and OWNER_BASE.is_file(), "game folders or the owner's pikes/base absent")
class BaseIdenticalTest(unittest.TestCase):
    def test_base_identical(self):
        import nefs_diff
        scratch = os.environ.get("PIKES_SCRATCH") or None
        root = pathlib.Path(tempfile.mkdtemp(prefix="pikes_base_", dir=scratch))
        self.addCleanup(shutil.rmtree, root, True)
        env = dict(os.environ, PIKES_ROOT=str(root), PIKES_DR1=str(DR1), PIKES_DR2=str(DR2))
        env.pop("PIKES_TRACE_DIR", None)
        r = subprocess.run([sys.executable, "-X", "utf8", str(SRC_DIR / "build_base.py")], cwd=str(root), env=env,
                           capture_output=True, text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, (r.stdout[-3000:] + "\n" + r.stderr[-3000:]).strip())
        built = root / "pikes" / "base" / "usa__pikes_peak.nefs"
        self.assertTrue(built.is_file())
        self.assertFalse((root / "work" / "base").exists(), "work/base left behind")
        d = nefs_diff.diff(built, OWNER_BASE)
        self.assertEqual((d["only_a"], d["only_b"], d["changed"]), ([], [], []))
        self.assertGreater(d["same"], 0)


if __name__ == "__main__":
    unittest.main()
