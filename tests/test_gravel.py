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
DR1_PP = None
try:
    DR1_PP = paths.DR1 / "tracks" / "locations" / "usa"
except SystemExit:
    pass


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

    @unittest.skipUnless(STAGE.exists() and DR1_PP and (DR1_PP / "pikes_peak_historic_02").is_dir(),
                         "needs the stage archive and DiRT Rally's Pikes folders")
    def test_build_gravel_overlay(self):
        import tempfile, gzip, struct, nefs_read, ptree, build_gravel
        with tempfile.TemporaryDirectory(dir=paths.ROOT / "work") as t:
            t = pathlib.Path(t)
            src = t / "dr1_gravel_tracksplit.pssg"
            src.write_bytes(gzip.decompress((DR1_PP / "pikes_peak_historic_02" / "tracksplit.pssg").read_bytes()))
            ov = t / "pikes" / build_gravel.OVERLAY_NAME
            build_gravel.main([str(STAGE)], out=t / "out", src=src, overlay=ov)
            a = nefs_read.Archive(ov)
            items = [i for i in a.items() if not i["is_dir"]]
            self.assertEqual([i["path"] for i in items], [gravel.STAGE_PREFIX + "tracksplit.pssg"])
            self.assertEqual(a.name(struct.unpack_from("<QII", a.h, a.p5)[1]), build_gravel.OVERLAY_NAME)
            root = ptree.parse(a.read(items[0]))[0]
            tex = {x.s("id"): image(x) for x in root.of("TEXTURE")}
            grav = {x.s("id"): x for x in ptree.parse(src.read_bytes())[0].of("TEXTURE")}
            self.assertEqual(tex["pke_pk_col_05_d.tga"], image(grav["pke_pk_historic_02_col_05_d.tga"]))
            first = ov.read_bytes()
            build_gravel.main([str(STAGE)], out=t / "out", src=src, overlay=ov)
            self.assertEqual(ov.read_bytes(), first)

    @unittest.skipUnless(STAGE.exists(), "needs the built stage archive (PIKES_ROOT)")
    def test_build_gravel_outputs(self):
        import tempfile, json, nefs_read, build_gravel
        a = nefs_read.Archive(STAGE)
        stage = {i["path"]: i for i in a.items()}
        with tempfile.TemporaryDirectory(dir=paths.ROOT / "work") as t:
            out = pathlib.Path(t)
            build_gravel.main([str(STAGE)], out=out, src=None)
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
            build_gravel.main([str(STAGE)], out=out, src=None)
            for r in gravel.REDIRECTED:
                self.assertEqual((out / (gravel.GRAVEL_PREFIX + r)).read_bytes(), first[r])


_TREES = {}


def trees():
    """(stage tracksplit, DR1 tarmac tracksplit, DR1 gravel tracksplit) trees, parsed once."""
    if not _TREES:
        import copy, gzip, ptree, nefs_read
        a = nefs_read.Archive(STAGE)
        it = next(i for i in a.items() if i["path"] == gravel.STAGE_PREFIX + "tracksplit.pssg")
        _TREES["stage"] = ptree.parse(a.read(it))[0]
        for k, v in (("tarmac", "pikes_peak"), ("gravel", "pikes_peak_historic_02")):
            _TREES[k] = ptree.parse(gzip.decompress((DR1_PP / v / "tracksplit.pssg").read_bytes()))[0]
    return _TREES


def image(t):
    return bytes(next(k for k in t.kids if k.t == "TEXTUREIMAGEBLOCK").kids[0].data)


class RoadLookTest(unittest.TestCase):
    def test_texture_map_rule(self):
        stage = ["pke_pk_bas_33a_d.tga", "pke_pk_bas_33a_n.tga", "pke_pk_col_30_d.tga", "pke_pk_col_05_d.tga",
                 "pke_pk_bas_07_d.tga", "pke_pk_bas_02_d.tga", "pke_pk_col_04_d.tga", "rock_d.tga"]
        grav = ["pke_pk_h2_bas_33a_d.tga", "pke_pk_h2_bas_33a_n.tga", "pke_pk_historic_col_30_d.tga",
                "pke_pk_historic_02_col_05_d.tga", "pke_pk_bas_07_d.tga", "pke_pk_historic_02_col_30_d.tga"]
        self.assertEqual(dict(gravel.texture_map(stage, grav)), {
            "pke_pk_bas_33a_d.tga": "pke_pk_h2_bas_33a_d.tga", "pke_pk_bas_33a_n.tga": "pke_pk_h2_bas_33a_n.tga",
            "pke_pk_col_30_d.tga": "pke_pk_historic_col_30_d.tga", "pke_pk_col_05_d.tga": "pke_pk_historic_02_col_05_d.tga",
            "pke_pk_bas_07_d.tga": "pke_pk_bas_07_d.tga"})

    def test_asphalt_becomes_gravel_road(self):
        """The grey asphalt base textures exist unchanged in the gravel file too, so they get the gravel-only road
        texture instead; their blend masks (_b) are left alone."""
        stage = ["pke_pk_bas_%s_%s.tga" % (n, k) for n in ("01", "03", "11", "11a", "20", "20a", "21", "47") for k in "dn"]
        stage += ["pke_pk_bas_01_b.tga"]
        grav = stage + ["pke_pk_bas_44_d.tga", "pke_pk_bas_44_n.tga"]
        got = dict(gravel.texture_map(stage, grav))
        for n in ("01", "03", "11", "11a", "20", "20a", "21", "47"):
            self.assertEqual(got["pke_pk_bas_%s_d.tga" % n], "pke_pk_bas_44_d.tga")
            self.assertEqual(got["pke_pk_bas_%s_n.tga" % n], "pke_pk_bas_44_n.tga")
        self.assertEqual(got["pke_pk_bas_01_b.tga"], "pke_pk_bas_01_b.tga")

    @unittest.skipUnless(STAGE.exists() and DR1_PP and (DR1_PP / "pikes_peak_historic_02").is_dir(),
                         "needs the stage archive and DiRT Rally's Pikes folders")
    def test_convert_texture_matches_stage(self):
        t = trees()
        st = {x.s("id"): x for x in t["stage"].of("TEXTURE")}
        tm = {x.s("id"): x for x in t["tarmac"].of("TEXTURE")}
        st_sc = {n.s("id"): n for n in t["stage"].of("PNTEXTURESCALING") if n.get("scale") is not None}
        tm_sc = {n.s("id"): n for n in t["tarmac"].of("PNTEXTURESCALING") if n.get("scale") is not None}
        mapped = [sid for sid, _ in gravel.texture_map(st, {x.s("id") for x in t["gravel"].of("TEXTURE")})]
        self.assertGreater(len(mapped), 60)
        for sid in mapped:
            ref = gravel._scaling_ref(st[sid])
            x = gravel.clone(tm[sid])
            gravel.convert_texture(x, gravel.is_rough(st[sid]), ref is not None)
            self.assertEqual(x.attrs, st[sid].attrs, sid)
            self.assertEqual(image(x), image(st[sid]), sid)
            if ref:
                sc = gravel.clone(tm_sc[ref]); gravel.convert_scaling(sc)
                self.assertEqual((sc.get("scale"), sc.get("min")), (st_sc[ref].get("scale"), st_sc[ref].get("min")), ref)

    @unittest.skipUnless(STAGE.exists() and DR1_PP and (DR1_PP / "pikes_peak_historic_02").is_dir(),
                         "needs the stage archive and DiRT Rally's Pikes folders")
    def test_substitute_keeps_ids(self):
        import ptree, nefs_read
        t = trees()
        a = nefs_read.Archive(STAGE)
        it = next(i for i in a.items() if i["path"] == gravel.STAGE_PREFIX + "tracksplit.pssg")
        stage = ptree.parse(a.read(it))[0]
        before = {x.s("id"): image(x) for x in stage.of("TEXTURE")}
        gr = {x.s("id"): x for x in t["gravel"].of("TEXTURE")}
        pairs = dict(gravel.texture_map(before, gr))
        stats = gravel.substitute(stage, t["gravel"])
        self.assertEqual(stats["texture replaced"], len(pairs))
        after = {x.s("id"): x for x in stage.of("TEXTURE")}
        self.assertEqual(set(after), set(before))
        for sid, x in after.items():
            if sid in pairs:
                self.assertEqual(x.s("texelFormat").split("_")[0], gr[pairs[sid]].s("texelFormat"), sid)
                g = image(gr[pairs[sid]])
                self.assertEqual(len(image(x)), len(g), sid)
                if not gravel.is_rough(x):
                    self.assertEqual(image(x), g, sid)
            else:
                self.assertEqual(image(x), before[sid], sid)


class InputsTest(unittest.TestCase):
    def test_gravel_input_declared(self):
        import extract_inputs, build_all
        e = [x for x in extract_inputs.load() if x["out"] == "work/gravel_src/dr1_gravel_tracksplit.pssg"]
        self.assertEqual(len(e), 1)
        self.assertEqual({k: e[0][k] for k in ("game", "source", "entry", "method", "params", "sha256")},
                         {"game": "dr1", "source": "tracks/locations/usa/pikes_peak_historic_02/tracksplit.pssg",
                          "entry": None, "method": "copy", "params": {"gunzip": True},
                          "sha256": "E6EF09D3785C80B170A5D9C097412054379ECE1302F2DA69C30FD0735AC1B1AB"})
        self.assertIn(("dr1", "tracks/locations/usa/pikes_peak_historic_02/tracksplit.pssg", "DiRT Rally, Pikes Peak",
                       ("extract",)), build_all.GAME_FILES)


if __name__ == "__main__":
    unittest.main()
