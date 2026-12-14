"""source/rain.py and build_rain.py: Pikes' road rains like stock DR2 roads, on tarmac and gravel runs alike."""
import pathlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
SRC_DIR = HERE.parent / "source"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))
import paths  # noqa: E402
import rain  # noqa: E402
from tests.test_gravel import mesh, road_colours  # noqa: E402

STAGE = paths.ROOT / "pikes" / "usa__pikes_peak.nefs"
PREFIX = "tracks/locations/usa/pikes_peak/"


def road_files(arch):
    return sorted(i["path"] for i in arch.items() if not i["is_dir"] and i["path"].startswith(PREFIX)
                  and (i["path"] == PREFIX + "tracksplit.pssg" or i["path"].endswith("/routesplit.pssg")))


class RainTest(unittest.TestCase):
    def test_road_rain(self):
        """Road vertices get stock DR2's rain bytes (byte 0 = 0: no water film; byte 3 = 230: water gathers in the
        texture's hollows); their other colour bytes, the rest of each vertex and every other mesh stay as they were."""
        import numpy as np
        import ptree
        cols = np.array([[76, 10, 0, 0], [191, 255, 4, 0], [30, 200, 0, 0]], np.uint8)
        road, rd = mesh("1", "terrain_road.fx", cols)
        flat, fd = mesh("2", "terrain_road_flat.fx", cols[:2], stride=12, off=0)
        bank, bd = mesh("3", "terrain_rockbank.fx", cols)
        root = ptree.N("LIBRARY", [], road + flat + bank)
        self.assertEqual(rain.road_rain(root), 5)
        got = road_colours(root)
        self.assertTrue((got[:, 0] == rain.RAIN_FILM).all() and (got[:, 3] == rain.RAIN_HOLLOWS).all())
        self.assertTrue((got[:, 1:3] == np.concatenate([cols, cols[:2]])[:, 1:3]).all())
        for nodes, before, off in ((road, rd, 4), (flat, fd, 0)):
            after = np.frombuffer(bytes(nodes[3].kids[1].data), np.uint8).reshape(before.shape)
            keep = [c for c in range(before.shape[1]) if c not in (off, off + 3)]
            self.assertTrue((after[:, keep] == before[:, keep]).all())
        self.assertEqual(bytes(bank[3].kids[1].data), bd.tobytes())



@unittest.skipUnless(STAGE.exists(), "needs the built stage archive (PIKES_ROOT)")
class StageRainTest(unittest.TestCase):
    def assert_rained(self, data, what):
        import ptree
        c = road_colours(ptree.parse(data)[0])
        self.assertGreater(len(c), 0, what)
        self.assertTrue((c[:, 0] == rain.RAIN_FILM).all() and (c[:, 3] == rain.RAIN_HOLLOWS).all(), what)

    def test_build_rain_writes_every_road_file(self):
        import nefs_read, build_rain
        a = nefs_read.Archive(STAGE)
        want = road_files(a)
        self.assertGreaterEqual(len(want), 5)
        with tempfile.TemporaryDirectory(dir=paths.ROOT / "work") as t:
            build_rain.main([str(STAGE), t])
            got = sorted(PREFIX + p.relative_to(t).as_posix() for p in pathlib.Path(t).rglob("*") if p.is_file())
            self.assertEqual(got, want)
            for p in got:
                self.assert_rained((pathlib.Path(t) / p[len(PREFIX):]).read_bytes(), p)

    def test_stage_road_rains_like_stock(self):
        """The built stage itself: no water film over Pikes' road on wet tarmac either."""
        import nefs_read
        a = nefs_read.Archive(STAGE)
        items = {i["path"]: i for i in a.items()}
        for p in road_files(a):
            self.assert_rained(a.read(items[p]), p)


if __name__ == "__main__":
    unittest.main()
