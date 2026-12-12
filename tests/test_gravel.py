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
            stage = nefs_read.Archive(STAGE)
            splits = sorted(i["path"] for i in stage.items() if i["path"].endswith("/routesplit.pssg"))
            self.assertGreaterEqual(len(splits), 4)
            self.assertEqual(sorted(i["path"] for i in items), sorted(splits + [gravel.STAGE_PREFIX + "tracksplit.pssg"]))
            self.assertEqual(a.name(struct.unpack_from("<QII", a.h, a.p5)[1]), build_gravel.OVERLAY_NAME)
            for i in items:                                                    # every road vertex rains like stock DR2
                c = road_colours(ptree.parse(a.read(i))[0])
                self.assertGreater(len(c), 0, i["path"])
                self.assertTrue((c[:, 0] == gravel.RAIN_FILM).all() and (c[:, 3] == gravel.RAIN_HOLLOWS).all(), i["path"])
            root = ptree.parse(a.read(next(i for i in items if i["path"].endswith("tracksplit.pssg"))))[0]
            tex = {x.s("id"): image(x) for x in root.of("TEXTURE")}
            grav = {x.s("id"): x for x in ptree.parse(src.read_bytes())[0].of("TEXTURE")}
            self.assertEqual(tex["pke_pk_col_05_d.tga"], image(grav["pke_pk_historic_02_col_05_d.tga"]))
            for i in gravel.HIDDEN_DECALS:
                self.assertTrue(all(b == 0 for k in range(0, len(tex[i]), 16) for b in tex[i][k:k + 8]), i)
            row = tex["pke_pk_bas_10_d.tga"][:256 * 16]                         # top block row of mip 0
            cb = gravel.VERGE_EDGES["10"] // 4
            self.assertEqual(row[255 * 16:256 * 16], row[(2 * cb - 256) * 16:(2 * cb - 255) * 16])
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
            routes = build_gravel.stage_routes(a)
            self.assertGreaterEqual(len(routes), 4)
            for r in gravel.REDIRECTED:
                got = (out / (gravel.GRAVEL_PREFIX + r)).read_bytes()
                codes = gravel.remap_jpk(a.read(stage[gravel.STAGE_PREFIX + r]), gravel.ROAD_CODES)[0]
                self.assertEqual(got, gravel.bump_jpk(codes, routes)[0])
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


class DecalTest(unittest.TestCase):
    def test_hide_decals(self):
        """Asphalt decals (lines, patches and cracks, tyre marks) turn fully transparent: every DXT5 alpha block of
        their diffuse map is zero, their colour blocks and every other texture stay as they were."""
        import ptree
        def tex(i, n):
            blk = ptree.N("TEXTUREIMAGEBLOCK", [], [ptree.N("TEXTUREIMAGEBLOCKDATA", [], None, bytes(range(256)) * n)])
            return ptree.N("TEXTURE", [("id", ptree.rs(i)), ("texelFormat", ptree.rs("dxt5_srgb"))], [blk])
        root = ptree.N("LIBRARY", [], [tex("pke_decal_lines_d.tga", 2), tex("pke_decal_damage_d.tga", 1),
                                          tex("pke_decal_bonus_d.tga", 1), tex("pke_decal_lines_n.tga", 1),
                                          tex("pke_pk_bas_20_d.tga", 1)])
        self.assertEqual(gravel.hide_decals(root), 3)
        for t in root.of("TEXTURE"):
            d = image(t)
            blocks = [d[i:i + 16] for i in range(0, len(d), 16)]
            if t.s("id") in gravel.HIDDEN_DECALS:
                self.assertTrue(all(b[:8] == bytes(8) for b in blocks), t.s("id"))
                self.assertEqual([b[8:] for b in blocks], [bytes(range(256))[i + 8:i + 16] for i in range(0, 256, 16)] * (len(d) // 256))
            else:
                self.assertEqual(d, bytes(range(256)) * (len(d) // 256))


def road_colours(root):
    """The Color stream bytes (n x 4) of every vertex drawn with a gravel.ROAD_SHADERS shader in the tree."""
    import numpy as np
    inst = {n.s("id"): n.s("shaderGroup").lstrip("#") for n in root.of("SHADERINSTANCE")}
    src = {n.s("id"): n for n in root.of("RENDERDATASOURCE")}
    blocks = {n.s("id"): n for n in root.of("DATABLOCK")}
    out, seen = [], set()
    for r in root.of("RENDERSTREAMINSTANCE"):
        if inst.get(r.s("shader").lstrip("#")) not in gravel.ROAD_SHADERS:
            continue
        for st in src[r.kids[0].s("source").lstrip("#")].kids:
            b = st.s("dataBlock").lstrip("#") if st.t == "RENDERSTREAM" else None
            if b is None or b in seen:
                continue
            seen.add(b)
            for d in (k for k in blocks[b].kids if k.t == "DATABLOCKSTREAM" and k.s("renderType") == "Color"):
                data = bytes(next(k for k in blocks[b].kids if k.t == "DATABLOCKDATA").data)
                out.append(np.frombuffer(data, np.uint8).reshape(-1, d.u("stride"))[:, d.u("offset"):d.u("offset") + 4])
    return np.concatenate(out) if out else np.zeros((0, 4), np.uint8)


def mesh(i, fx, colours, stride=8, off=4):
    """A shader instance, a render stream instance and the data block holding these vertex colours."""
    import numpy as np
    import ptree
    data = np.zeros((len(colours), stride), np.uint8)
    data[:, :off] = 7
    data[:, off:off + 4] = colours
    data[:, off + 4:] = 9
    si = ptree.N("SHADERINSTANCE", [("id", ptree.rs("s" + i)), ("shaderGroup", ptree.rs("#" + fx))], [])
    rsi = ptree.N("RENDERSTREAMINSTANCE", [("shader", ptree.rs("#s" + i))],
                  [ptree.N("RENDERINSTANCESOURCE", [("source", ptree.rs("#r" + i))], None)])
    rds = ptree.N("RENDERDATASOURCE", [("id", ptree.rs("r" + i))],
                  [ptree.N("RENDERSTREAM", [("dataBlock", ptree.rs("#b" + i))], None)])
    db = ptree.N("DATABLOCK", [("id", ptree.rs("b" + i))],
                 [ptree.N("DATABLOCKSTREAM", [("renderType", ptree.rs("Color")), ("dataType", ptree.rs("uint_color_argb")),
                                              ("stride", ptree.ru(stride)), ("offset", ptree.ru(off))], None),
                  ptree.N("DATABLOCKDATA", [], None, data.tobytes())])
    return [si, rsi, rds, db], data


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
        self.assertEqual(gravel.road_rain(root), 5)
        got = road_colours(root)
        self.assertTrue((got[:, 0] == gravel.RAIN_FILM).all() and (got[:, 3] == gravel.RAIN_HOLLOWS).all())
        self.assertTrue((got[:, 1:3] == np.concatenate([cols, cols[:2]])[:, 1:3]).all())
        for nodes, before, off in ((road, rd, 4), (flat, fd, 0)):
            after = np.frombuffer(bytes(nodes[3].kids[1].data), np.uint8).reshape(before.shape)
            keep = [c for c in range(before.shape[1]) if c not in (off, off + 3)]
            self.assertTrue((after[:, keep] == before[:, keep]).all())
        self.assertEqual(bytes(bank[3].kids[1].data), bd.tobytes())


class VergeTest(unittest.TestCase):
    def test_fill_verges(self):
        """The asphalt band on the right of a listed verge texture takes the verge's own blocks, mirrored from just
        inside it, on every mip at least 4 blocks wide; the rest of the texture and other textures stay as they were."""
        import numpy as np
        import ptree
        w, h, levels = 64, 32, 4                            # mips 16x8, 8x4, 4x2, 2x1 blocks
        sizes = [max(1, (w >> m) // 4) * max(1, (h >> m) // 4) for m in range(levels)]
        orig = np.arange(sum(sizes) * 16, dtype=np.uint32).astype(np.uint8).reshape(-1, 16)
        orig[:, 0] = np.arange(sum(sizes)) % 251             # every block distinct

        def tex(i):
            blk = ptree.N("TEXTUREIMAGEBLOCK", [], [ptree.N("TEXTUREIMAGEBLOCKDATA", [], None, orig.tobytes())])
            return ptree.N("TEXTURE", [("id", ptree.rs(i)), ("width", ptree.ru(w)), ("height", ptree.ru(h)),
                                       ("texelFormat", ptree.rs("dxt5_srgb")),
                                       ("numberMipMapLevels", ptree.ru(levels))], [blk])
        root = ptree.N("LIBRARY", [], [tex("pke_pk_bas_10_d.tga"), tex("pke_pk_bas_10_n.tga"),
                                          tex("pke_pk_bas_10_b.tga"), tex("pke_pk_bas_01_d.tga")])
        self.assertEqual(gravel.fill_verges(root), 2)
        cut = gravel.VERGE_EDGES["10"]
        for t in root.of("TEXTURE"):
            got = np.frombuffer(image(t), np.uint8).reshape(-1, 16)
            if t.s("id") not in ("pke_pk_bas_10_d.tga", "pke_pk_bas_10_n.tga"):
                self.assertTrue((got == orig).all(), t.s("id"))
                continue
            off = 0
            for m, n in enumerate(sizes):
                bw, bh = max(1, (w >> m) // 4), max(1, (h >> m) // 4)
                a, b = orig[off:off + n].reshape(bh, bw, 16), got[off:off + n].reshape(bh, bw, 16)
                if bw < 4:
                    self.assertTrue((a == b).all())
                else:
                    cb = cut * bw // 1024
                    self.assertTrue((b[:, :cb] == a[:, :cb]).all())
                    for x in range(cb, bw):
                        self.assertTrue((b[:, x] == a[:, 2 * cb - 1 - x]).all(), (m, x))
                off += n


def gates_straight(n=40, half=4.0):
    """A straight road along +x, 2 m gates, left side at +z."""
    return [((x, 0.0, 0.0), (x, 0.0, half), (x, 0.0, -half)) for x in range(0, 2 * n, 2)]


class BumpTest(unittest.TestCase):
    def test_bump_field(self):
        import numpy as np
        x, z = np.meshgrid(np.arange(-500, 500, 0.7), np.arange(-500, 500, 0.7))
        b = gravel.bump_height(x.ravel(), z.ravel())
        self.assertTrue(np.array_equal(b, gravel.bump_height(x.ravel(), z.ravel())))
        self.assertLessEqual(np.abs(b).max(), gravel.BUMP_MAX + 1e-9)
        self.assertTrue(0.025 < b.std() < 0.045, b.std())
        self.assertLess(abs(b.mean()), 0.005)

    def test_road_weight(self):
        import numpy as np
        g = gates_straight()
        pts = np.array([[30, 0.0], [30, 3.0], [30, -3.4], [30, 4.25], [30, 5.0], [30, 7.0], [200, 0.0]])
        w = gravel.road_weight(pts[:, 0], pts[:, 1], g)
        self.assertEqual(list(w[:3]), [1.0, 1.0, 1.0])
        self.assertTrue(0.0 < w[3] < 1.0 and 0.0 < w[4] < w[3], w)
        self.assertEqual(list(w[5:]), [0.0, 0.0])

    @unittest.skipUnless(STAGE.exists(), "needs the built stage archive (PIKES_ROOT)")
    def test_bump_stage_route(self):
        import numpy as np, nefs_read
        a = nefs_read.Archive(STAGE)
        items = {i["path"]: i for i in a.items() if not i["is_dir"]}
        d = a.read(items[gravel.STAGE_PREFIX + "route_0/track.jpk"])
        g = gravel.route_gates([a.read(items[gravel.STAGE_PREFIX + "route_0/progress_track.xml"])])
        out, n = gravel.bump_jpk(d, g)
        self.assertEqual(len(out), len(d))
        self.assertGreater(n, 100000)
        before, after = gravel.jpk_vertices(d), gravel.jpk_vertices(out)
        self.assertTrue(np.array_equal(before[:, [0, 2]], after[:, [0, 2]]))
        dy = after[:, 1] - before[:, 1]
        self.assertLessEqual(np.abs(dy).max(), gravel.BUMP_MAX + 1e-4)
        far = gravel.road_weight(before[:, 0], before[:, 2], g) == 0
        self.assertTrue(np.all(dy[far] == 0))
        # vertices at the same place (shared by neighbouring leaves) move together: no seams
        key = np.round(before[:, [0, 2]], 3)
        _, inv = np.unique(key, axis=0, return_inverse=True)
        spread = np.zeros(inv.max() + 1); lo = np.full(inv.max() + 1, 9.0); hi = np.full(inv.max() + 1, -9.0)
        np.minimum.at(lo, inv.ravel(), dy); np.maximum.at(hi, inv.ravel(), dy)
        self.assertLess((hi - lo).max(), 1e-3)
        # every changed byte is a vertex height
        changed = np.flatnonzero(np.frombuffer(out, np.uint8) != np.frombuffer(d, np.uint8))
        self.assertTrue(set(changed.tolist()) <= gravel.height_bytes(d))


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
