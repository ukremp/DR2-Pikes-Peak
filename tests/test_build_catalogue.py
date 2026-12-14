"""source/build_catalogue.py: the Pikes location, its four tarmac stages and their four hidden gravel twins."""
import contextlib
import io
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
SRC_DIR = HERE.parent / "source"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))
import build_catalogue as bc  # noqa: E402
from ctpk import Ctpk, fields  # noqa: E402


def recs(c, th):
    return [(rid, dict((f, v) for f, w, v in fields(m))) for rid, m, _p in c.records(th)[0]]


@unittest.skipUnless(bc.SRC.is_file(), "needs work/dr2files/game_1.dat__catalogues__base.ctpk under PIKES_ROOT")
class CatalogueTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        out = pathlib.Path(cls.tmp.name) / "base.ctpk"
        with mock.patch.object(bc, "OUT", out), contextlib.redirect_stdout(io.StringIO()):
            bc.main()
        cls.src, cls.out = Ctpk(bc.SRC.read_bytes()), Ctpk(out.read_bytes())
        cls.report = __import__("json").loads((out.parent / "build-report.json").read_text())

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_gravel_twins_follow_the_tarmac_routes(self):
        routes = recs(self.out, bc.ROUTE_T)
        tarmac, grav = routes[-8:-4], routes[-4:]
        self.assertEqual([r for r, _ in tarmac], [v["id"] for v in self.report["routes"].values()])
        self.assertEqual([r for r, _ in grav], [r + 4 for r, _ in tarmac])
        self.assertEqual(self.report["gravel_routes"], {s: v["id"] + 4 for s, v in self.report["routes"].items()})
        for (tid, t), (gid, g) in zip(tarmac, grav):
            self.assertEqual(t[47], bc.SURFACE_TARMAC)
            self.assertEqual(g[47], bc.SURFACE_GRAVEL)
            self.assertEqual(g[5], self.report["gravel_region_id"])
            self.assertEqual(t[5], self.report["region_id"])
            self.assertEqual({k: v for k, v in g.items() if k not in (1, 5, 47)},
                             {k: v for k, v in t.items() if k not in (1, 5, 47)})

    def test_hidden_gravel_region_is_last(self):
        regions = recs(self.out, bc.REGION_T)
        stock = len(recs(self.src, bc.REGION_T))
        self.assertEqual(len(regions), stock + 2)                      # the plugin: Pikes at [stock], gravel at [stock+1]
        (pid, p), (gid, g) = regions[stock], regions[stock + 1]
        self.assertEqual((pid, gid), (self.report["region_id"], self.report["gravel_region_id"]))
        self.assertEqual(g[7], bc.REGION_KIND)
        self.assertEqual({k: v for k, v in g.items() if k not in (1, 5)}, {k: v for k, v in p.items() if k not in (1, 5)})
        for th in bc.REGION_LINKED:
            linked = [r[2] for _i, r in recs(self.out, th)]
            self.assertEqual(linked.count(gid), linked.count(pid), hex(th))
            self.assertGreater(linked.count(pid), 0, hex(th))

    def test_per_route_records_for_every_new_route(self):
        new = [v["id"] for v in self.report["routes"].values()] + list(self.report["gravel_routes"].values())
        for th, rf in bc.PER_ROUTE.items():
            refs = [r.get(rf) for _i, r in recs(self.out, th)]
            counts = {rid: refs.count(rid) for rid in new}
            self.assertEqual(len(set(counts.values())), 1, (hex(th), counts))
            self.assertGreater(counts[new[0]], 0, hex(th))

    def test_tarmac_records_come_first_and_stock_blocks_stay(self):
        """Gravel records are appended after everything the tarmac build made, so tarmac ids do not move."""
        for th in (bc.ROUTE_T, bc.REGION_T, bc.LOC_T) + tuple(bc.PER_ROUTE) + bc.REGION_LINKED:
            before = recs(self.src, th)
            self.assertEqual(recs(self.out, th)[:len(before)], before, hex(th))
        for th in bc.PER_ROUTE:
            got = recs(self.out, th)
            tarmac_ids = {v["id"] for v in self.report["routes"].values()}
            gravel_ids = set(self.report["gravel_routes"].values())
            kinds = ["t" if r.get(bc.PER_ROUTE[th]) in tarmac_ids else "g" if r.get(bc.PER_ROUTE[th]) in gravel_ids else "s"
                     for _i, r in got]
            self.assertRegex("".join(kinds), r"^s*t+g+$", hex(th))       # stock, then tarmac, then gravel
        for h in self.src.blocks:
            if not (h in (bc.LOC_T, bc.ROUTE_T, bc.REGION_T) or h in bc.PER_ROUTE or h in bc.REGION_LINKED):
                self.assertEqual(self.out.b[slice(*self.out.blocks[h])], self.src.b[slice(*self.src.blocks[h])], hex(h))


if __name__ == "__main__":
    unittest.main()
