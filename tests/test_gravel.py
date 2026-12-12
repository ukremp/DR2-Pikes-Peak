"""source/gravel.py and build_gravel.py: the gravel copies of the Pikes stage's collision and road look."""
import pathlib
import struct
import sys
import unittest

HERE = pathlib.Path(__file__).resolve().parent
SRC_DIR = HERE.parent / "source"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))
import paths  # noqa: E402
import gravel  # noqa: E402

STAGE = paths.ROOT / "pikes" / "usa__pikes_peak.nefs"


def leaf(codes, body=b"\x11" * 40):
    """A collision leaf: 0x34 bytes of header, then the 8 material codes, then data."""
    assert len(codes) == 8
    return bytes(range(0x34)) + b"".join(codes) + body


def jpk(blobs):
    """A track.jpk as convert_collision writes it: count at +8, names offset at +0x14, 32-byte table at +0x20."""
    names = [b"qt.info" if n == "qt" else n.encode() for n, _ in blobs]
    n = len(blobs)
    names_at = 0x20 + 32 * n
    nm_offs, nb = [], b""
    for s in names:
        nm_offs.append(names_at + len(nb)); nb += s + b"\0"
    data_at = (names_at + len(nb) + 15) & ~15
    out = bytearray(0x20)
    struct.pack_into("<I", out, 8, n); struct.pack_into("<I", out, 0x14, names_at)
    table, data, cur = b"", b"", data_at
    for off, (_, b) in zip(nm_offs, blobs):
        table += struct.pack("<IIII", off, len(b), cur, len(b)) + bytes(16)
        pad = (-len(b)) % 16
        data += b + bytes(pad); cur += len(b) + pad
    out += table + nb
    out += bytes(data_at - len(out))
    return bytes(out + data)


OTHER = [b"GRS+", b"ROK+", b"DRT+", b"MUD+", b"RBK+", b"GHD+", b"GLD+"]


class RemapTest(unittest.TestCase):
    def test_remap_only_codes(self):
        a = leaf([b"TSD+"] + OTHER)
        b = leaf([b"GRS+", b"TSD+"] + OTHER[1:])
        src = jpk([("l0", a), ("l1", b)])
        out, counts = gravel.remap_jpk(src, {b"TSD+": b"GMD+"})
        self.assertEqual(len(out), len(src))
        self.assertEqual(counts, {b"TSD+": 2})
        want = jpk([("l0", leaf([b"GMD+"] + OTHER)), ("l1", leaf([b"GRS+", b"GMD+"] + OTHER[1:]))])
        self.assertEqual(out, want)
        self.assertEqual(gravel.code_use(out)[b"GMD+"], 2)
        self.assertNotIn(b"TSD+", gravel.code_use(out))

    def test_qt_info_untouched(self):
        qt = b"TSD+" * 30                       # a qt.info blob that happens to hold the code bytes
        src = jpk([("qt", qt), ("l0", leaf([b"TSD+"] + OTHER))])
        out, counts = gravel.remap_jpk(src, {b"TSD+": b"GMD+"})
        self.assertEqual(counts, {b"TSD+": 1})
        self.assertIn(qt, out)

    def test_table(self):
        self.assertEqual(gravel.ROAD_CODES, {b"TSD+": b"GMD+", b"TRD+": b"GMD+", b"CON+": b"GMD+"})

    @unittest.skipUnless(STAGE.exists(), "needs the built stage archive (PIKES_ROOT)")
    def test_stage_route2(self):
        import nefs_read
        a = nefs_read.Archive(STAGE)
        it = next(i for i in a.items() if i["path"] == "tracks/locations/usa/pikes_peak/route_2/track.jpk")
        src = a.read(it)
        out, counts = gravel.remap_jpk(src, gravel.ROAD_CODES)
        self.assertEqual(len(out), len(src))
        use = gravel.code_use(out)
        for code in gravel.ROAD_CODES:
            self.assertNotIn(code, use)
        self.assertEqual(use[b"GMD+"], gravel.code_use(src)[b"GMD+"] + sum(counts.values()))


class BuildTest(unittest.TestCase):
    def test_frontend_parts_order(self):
        import build_all
        self.assertEqual([p for p, _, _ in build_all.FRONTEND], ["assets", "catalogue", "gravel", "archive"])
        self.assertEqual(dict((p, (s, r)) for p, s, r in build_all.FRONTEND)["gravel"], ("build_gravel.py", True))

    @unittest.skipUnless(STAGE.exists(), "needs the built stage archive (PIKES_ROOT)")
    def test_build_gravel_outputs(self):
        import tempfile, json, nefs_read, build_gravel
        a = nefs_read.Archive(STAGE)
        stage = {i["path"]: i for i in a.items()}
        with tempfile.TemporaryDirectory(dir=paths.ROOT / "work") as t:
            out = pathlib.Path(t)
            build_gravel.main([str(STAGE)], out=out)
            files = sorted(p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file())
            want = sorted(gravel.GRAVEL_PREFIX + r for r in gravel.REDIRECTED)
            self.assertEqual(files, sorted(want + ["build-report.json"]))
            first = {}
            for r in gravel.REDIRECTED:
                got = (out / (gravel.GRAVEL_PREFIX + r)).read_bytes()
                self.assertEqual(got, gravel.remap_jpk(a.read(stage[gravel.STAGE_PREFIX + r]), gravel.ROAD_CODES)[0])
                first[r] = got
            report = json.loads((out / "build-report.json").read_text())
            self.assertEqual(set(report["files"]), set(want))
            build_gravel.main([str(STAGE)], out=out)
            for r in gravel.REDIRECTED:
                self.assertEqual((out / (gravel.GRAVEL_PREFIX + r)).read_bytes(), first[r])


if __name__ == "__main__":
    unittest.main()
