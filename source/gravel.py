"""The gravel surface of Pikes Peak: shared pieces of build_gravel.py.

Gravel runs load the stage unchanged except for the collision files the plugin redirects to gravel copies under
GRAVEL_PREFIX inside pikes_frontend.nefs, and an overlay archive it mounts on top of the stage. This module makes:

  collision   route_N/track.jpk with the road's surface codes changed to gravel (remap_jpk) and a fixed field of
              dips and bumps added to the road's vertex heights (bump_jpk). Sizes and every other byte stay.
  road look   tracksplit.pssg with the road textures of DiRT Rally's gravel Pikes (pikes_peak_historic_02) in place
              of the tarmac ones (texture_map, substitute) and the asphalt decals made transparent (hide_decals).
              Ids, shaders and geometry stay.
"""
import collections
import re
import struct

import numpy as np

GRAVEL_PREFIX = "tracks/locations/usa/pikes_peak/gravel/"
STAGE_PREFIX = "tracks/locations/usa/pikes_peak/"
# The location-relative files the plugin redirects on a gravel run (plugin_src/redirect.h holds the same list).
REDIRECTED = tuple(f"route_{n}/track.jpk" for n in range(6))

# DR2 surface codes (game_1.dat surface_materials.xml). The road of the tarmac stage becomes medium gravel, the
# surface of DiRT Rally's own gravel Pikes (pikes_peak_historic_02), which the game turns wet (GMW+) in the rain.
ROAD_CODES = {
    b"TSD+": b"GMD+",   # TARMAC_SMOOTHDRY -> GRAV_MEDDRY
    b"TRD+": b"GMD+",   # TARMAC_ROUGHDRY  -> GRAV_MEDDRY
    b"CON+": b"GMD+",   # CONCRETE         -> GRAV_MEDDRY (DiRT Rally's gravel Pikes has almost none: it was road)
}
CODES_AT, CODE_COUNT = 0x34, 8          # each leaf's material code table


def _leaves(d):
    """(offset, size) of every collision leaf, as convert.convert_collision walks them (qt.info skipped)."""
    n = struct.unpack_from("<I", d, 8)[0]
    for k in range(n):
        nm, sz, off, _ = struct.unpack_from("<IIII", d, 0x20 + k * 32)
        if d[nm:d.index(b"\0", nm)] == b"qt.info":
            continue
        yield off, sz


def remap_jpk(data, table):
    """Returns (new track.jpk bytes, Counter of rewritten code slots by source code)."""
    out = bytearray(data)
    counts = collections.Counter()
    for off, sz in _leaves(data):
        assert sz >= CODES_AT + 4 * CODE_COUNT
        for j in range(CODE_COUNT):
            at = off + CODES_AT + 4 * j
            code = bytes(out[at:at + 4])
            if code in table:
                out[at:at + 4] = table[code]
                counts[code] += 1
    assert len(out) == len(data)
    return bytes(out), counts


def code_use(data):
    """Counter of material code slots over all leaves."""
    c = collections.Counter()
    for off, _ in _leaves(data):
        for j in range(CODE_COUNT):
            at = off + CODES_AT + 4 * j
            c[bytes(data[at:at + 4])] += 1
    return c


# ---------------------------------------------------------------- road look
# Tarmac stage texture -> DiRT Rally gravel texture. Section numbers match between the two versions:
#   pke_pk_col_NN_d      <- pke_pk_historic_02_col_NN_d (sections 01-25) or pke_pk_historic_col_NN_d (26-38)
#   pke_pk_bas_X_{d,n,b} <- pke_pk_h2_bas_X_* (the gravel road's own detail maps), else the gravel file's own
#                           pke_pk_bas_X_* where it has one; anything else keeps its tarmac texture.
# DiRT Rally's grey asphalt base textures (lower road, car parks, the road edge of some verges). The gravel file keeps
# them unchanged, so they get its gravel-only road texture, bas_44, instead.
ASPHALT = ("01", "03", "11", "11a", "20", "20a", "21", "47")
GRAVEL_ROAD = "44"


def texture_map(stage_ids, gravel_ids):
    gravel_ids = set(gravel_ids)
    out = []
    for sid in sorted(stage_ids):
        m = re.fullmatch(r"pke_pk_col_(\d\d)_d\.tga", sid)
        if m:
            n = int(m.group(1))
            g = f"pke_pk_historic_02_col_{m.group(1)}_d.tga" if n <= 25 else f"pke_pk_historic_col_{m.group(1)}_d.tga"
            if g in gravel_ids:
                out.append((sid, g))
            continue
        m = re.fullmatch(r"pke_pk_bas_(\w+?)_([dnb])\.tga", sid)
        if m:
            road = [f"pke_pk_bas_{GRAVEL_ROAD}_{m.group(2)}.tga"] if m.group(1) in ASPHALT and m.group(2) in "dn" else []
            for g in road + [f"pke_pk_h2_bas_{m.group(1)}_{m.group(2)}.tga", sid]:
                if g in gravel_ids:
                    out.append((sid, g))
                    break
    return out


# The per-texture part of convert.convert_scene (convert.py is not imported: it loads DR2's shader pack at import).
# tests/test_gravel.py checks that converting DiRT Rally's tarmac textures this way gives the stage's bytes exactly.
SRGB = re.compile(r"(_d\.tga$|_cm\.tga$|^low_)", re.I)


def spec_to_roughness(data):
    """convert.spec_to_roughness: DR1 diffuse alpha (a specular mask) -> DR2 roughness, DXT5 alpha blocks only."""
    a = np.frombuffer(bytes(data), dtype=np.uint8).reshape(-1, 16).copy()
    a0, a1 = a[:, 0].astype(np.int32), a[:, 1].astype(np.int32)
    g = lambda x: np.clip(245 - x, 180, 250)   # noqa: E731
    bits = np.zeros(len(a), dtype=np.uint64)
    for i in range(6):
        bits |= a[:, 2 + i].astype(np.uint64) << np.uint64(8 * i)
    LUT = np.array([1, 0, 7, 6, 5, 4, 3, 2], dtype=np.uint64)
    out = np.zeros(len(a), dtype=np.uint64)
    for i in range(16):
        out |= LUT[(bits >> np.uint64(3 * i)) & np.uint64(7)] << np.uint64(3 * i)
    n0, n1 = g(a1), g(a0)
    eight = (a0 > a1) & (n0 > n1)
    flat = ~eight
    fv = g((a0 + a1) // 2)
    n0 = np.where(flat, fv, n0)
    n1 = np.where(flat, fv, n1)
    out = np.where(flat, np.uint64(0), out)
    a[:, 0], a[:, 1] = n0, n1
    for i in range(6):
        a[:, 2 + i] = ((out >> np.uint64(8 * i)) & np.uint64(255)).astype(np.uint8)
    return a.tobytes()


def clone(n):
    """A deep copy of a ptree node (its data may be a memoryview into the parsed file)."""
    from ptree import N
    return N(n.t, list(n.attrs), [clone(k) for k in n.kids] if n.kids is not None else None,
             bytes(n.data) if n.data is not None else None)


def _image(t):
    return next(k for k in t.kids if k.t == "TEXTUREIMAGEBLOCK").kids[0]


def is_rough(t):
    """The stage converted every DXT5 diffuse (_d) road texture's alpha to roughness."""
    return t.s("id").endswith("_d.tga") and t.s("texelFormat").startswith("dxt5")


def convert_texture(t, rough, scaled):
    """A DR1 TEXTURE node -> DR2, in place, as convert.convert_scene does it."""
    from ptree import rs, ru
    if rough and t.s("texelFormat") == "dxt5":
        d = _image(t)
        d.data = spec_to_roughness(d.data)
    fmt = t.s("texelFormat")
    if not scaled and SRGB.search(t.s("id")) and fmt in ("dxt1", "dxt5"):
        t.set("texelFormat", rs(fmt + "_srgb"))
    if t.get("arraySize") is None:
        pos = next(i for i, (k, _) in enumerate(t.attrs) if k == "imageBlockCount")
        t.attrs.insert(pos, ("arraySize", ru(1)))


def convert_scaling(n):
    """A DR1 PNTEXTURESCALING node -> DR2 (linear output), in place, as convert.convert_scene does it."""
    s_ = struct.unpack(">4f", n.get("scale"))
    m_ = struct.unpack(">4f", n.get("min"))
    lo = [max(m, 0.0) ** 2.2 for m in m_[:3]]
    hi = [max(m + s, 0.0) ** 2.2 for m, s in zip(m_[:3], s_[:3])]
    n.set("scale", struct.pack(">4f", *[h - l for h, l in zip(hi, lo)], s_[3]))
    n.set("min", struct.pack(">4f", *lo, m_[3]))


def _scaling_ref(t):
    u = next((k for k in t.kids if k.t == "USERDATA"), None)
    return u.s("object").lstrip("#") if u is not None else None


def substitute(stage_root, dr1_root):
    """Puts DiRT Rally's gravel road textures into the stage's tracksplit tree, in place. Returns a Counter."""
    stats = collections.Counter()
    st = {t.s("id"): t for t in stage_root.of("TEXTURE")}
    gr = {t.s("id"): t for t in dr1_root.of("TEXTURE")}
    st_scale = {n.s("id"): n for n in stage_root.of("PNTEXTURESCALING") if n.get("scale") is not None}
    gr_scale = {n.s("id"): n for n in dr1_root.of("PNTEXTURESCALING") if n.get("scale") is not None}
    for sid, gid in texture_map(st, gr):
        old, new = st[sid], clone(gr[gid])
        sref, gref = _scaling_ref(old), _scaling_ref(new)
        assert (sref is None) == (gref is None), (sid, gid)
        convert_texture(new, is_rough(old), sref is not None)
        new.set("id", old.get("id"))
        if sref is not None:                     # the stage's own scaling object takes the gravel colour range
            sc = clone(gr_scale[gref])
            convert_scaling(sc)
            st_scale[sref].set("scale", sc.get("scale")); st_scale[sref].set("min", sc.get("min"))
            new.kids = [k for k in old.kids if k.t == "USERDATA"] + [k for k in new.kids if k.t != "USERDATA"]
            stats["colour scaling replaced"] += 1
        old.attrs, old.kids, old.data = new.attrs, new.kids, new.data
        stats["texture replaced"] += 1
    return stats


# ---------------------------------------------------------------- asphalt decals
# The tarmac stage's decal_ao decals: painted lines, asphalt patches and cracks, tyre marks and the like. Their
# diffuse alpha is the decal's opacity, so zeroing it hides the decal on gravel runs.
HIDDEN_DECALS = ("pke_decal_lines_d.tga", "pke_decal_damage_d.tga", "pke_decal_bonus_d.tga")


def hide_decals(root):
    """Zeroes every DXT5 alpha block of the HIDDEN_DECALS diffuse maps in the tree, in place. Returns how many."""
    n = 0
    for t in root.of("TEXTURE"):
        if t.s("id") not in HIDDEN_DECALS:
            continue
        assert t.s("texelFormat").startswith("dxt5"), t.s("id")
        node = next(k for k in t.kids if k.t == "TEXTUREIMAGEBLOCK").kids[0]
        a = np.frombuffer(bytes(node.data), np.uint8).reshape(-1, 16).copy()
        a[:, :8] = 0
        node.data = a.tobytes()
        n += 1
    return n


# ---------------------------------------------------------------- verge edges
# Many of DiRT Rally's verge textures (pke_pk_bas_X, 1024 px wide) end on the right in a band of the asphalt road edge,
# some with a concrete gutter. On the gravel road that band reads as a grey kerb, so gravel runs fill it with the
# verge's own dirt, mirrored from just inside it. Value: the band's first column at 1024 px (measured on the textures).
VERGE_EDGES = {"05": 960, "06": 960, "07": 960, "08": 832, "09": 960, "10": 640, "14": 704, "17": 960, "26": 640,
               "27": 944, "28": 960, "46": 960}


def fill_verges(root):
    """Fills the VERGE_EDGES band of those diffuse and normal maps in the tree, in place. Returns how many maps."""
    n = 0
    for t in root.of("TEXTURE"):
        m = re.fullmatch(r"pke_pk_bas_(\w+?)_([dn])\.tga", t.s("id"))
        if not m or m.group(1) not in VERGE_EDGES:
            continue
        assert t.s("texelFormat").startswith("dxt5"), t.s("id")
        node = _image(t)
        a = np.frombuffer(bytes(node.data), np.uint8).reshape(-1, 16).copy()
        w, h, off = t.u("width"), t.u("height"), 0
        for level in range(t.u("numberMipMapLevels")):
            bw, bh = max(1, (w >> level) // 4), max(1, (h >> level) // 4)
            if bw >= 4:                          # smaller mips are left alone (their padding is not known)
                blk = a[off:off + bw * bh].reshape(bh, bw, 16)
                cb = VERGE_EDGES[m.group(1)] * bw // 1024
                blk[:, cb:] = blk[:, 2 * cb - bw:cb][:, ::-1]
            off += bw * bh
        node.data = a.tobytes()
        n += 1
    return n


# ---------------------------------------------------------------- rain
# DR2's road shaders (terrain_road, terrain_road_flat) take rain from two bytes of each vertex's colour, in memory order
# A R G B -> shader w x y z: w is a water film over the whole surface, z lets water gather in the texture's hollows
# (and darkens it). Every stock road, tarmac or gravel (New England, Greece), has about w 0 and z 230; Pikes' road
# meshes came from DiRT Rally with w 76-191 and z 0, so in the rain its road turned into one mirror. Gravel runs get
# the stock values (tarmac runs keep theirs).
ROAD_SHADERS = ("terrain_road.fx", "terrain_road_flat.fx")
RAIN_FILM, RAIN_HOLLOWS = 0, 230


def road_rain(root):
    """Sets the rain bytes of every vertex drawn with a ROAD_SHADERS shader, in place. Returns how many vertices."""
    inst = {n.s("id"): n.s("shaderGroup").lstrip("#") for n in root.of("SHADERINSTANCE")}
    src = {n.s("id"): n for n in root.of("RENDERDATASOURCE")}
    blocks = {n.s("id"): n for n in root.of("DATABLOCK")}
    done, n = set(), 0
    for r in root.of("RENDERSTREAMINSTANCE"):
        if inst.get(r.s("shader").lstrip("#")) not in ROAD_SHADERS:
            continue
        for st in src[r.kids[0].s("source").lstrip("#")].kids:
            if st.t != "RENDERSTREAM" or st.s("dataBlock").lstrip("#") in done:
                continue
            db = blocks[st.s("dataBlock").lstrip("#")]
            done.add(db.s("id"))
            for d in (k for k in db.kids if k.t == "DATABLOCKSTREAM" and k.s("renderType") == "Color"):
                assert d.s("dataType") == "uint_color_argb", d.s("dataType")
                node = next(k for k in db.kids if k.t == "DATABLOCKDATA")
                a = np.frombuffer(bytes(node.data), np.uint8).reshape(-1, d.u("stride")).copy()
                a[:, d.u("offset")], a[:, d.u("offset") + 3] = RAIN_FILM, RAIN_HOLLOWS
                node.data = a.tobytes()
                n += len(a)
    return n


# ---------------------------------------------------------------- dips and bumps
# Pikes' road is smooth asphalt geometry; gravel stages roll. Gravel runs add a fixed bump field to the heights of the
# collision vertices on the road (the road look stays as it is: wheels sink or rise a few centimetres at most).
# Sum of plane waves: (shortest, longest wavelength in metres, amplitude in metres, how many).
BUMP_BANDS = ((25.0, 45.0, 0.020, 4), (8.0, 15.0, 0.012, 4), (3.0, 6.0, 0.006, 4))
BUMP_SEED = 1977
BUMP_MAX = sum(a * n for _, _, a, n in BUMP_BANDS)
FADE_IN, FADE_OUT = 0.5, 1.5        # full bumps up to 0.5 m inside the gate edge, none 1.5 m outside it
LATTICE = 0.5                       # road weight grid (metres)


def _waves():
    rng = np.random.default_rng(BUMP_SEED)
    out = []
    for lo, hi, amp, n in BUMP_BANDS:
        for _ in range(n):
            lam, ang, ph = rng.uniform(lo, hi), rng.uniform(0, np.pi), rng.uniform(0, 2 * np.pi)
            k = 2 * np.pi / lam
            out.append((k * np.cos(ang), k * np.sin(ang), ph, amp))
    return out


def bump_height(x, z):
    x, z = np.asarray(x, np.float64), np.asarray(z, np.float64)
    h = np.zeros(np.broadcast(x, z).shape)
    for kx, kz, ph, amp in _waves():
        h += amp * np.sin(kx * x + kz * z + ph)
    return h


def route_gates(xmls):
    """progress_track.xml bytes, one per route -> list of routes, each a list of (crossing, left, right)."""
    import ego_formats
    routes = []
    for b in xmls:
        root = ego_formats.read_xml(b)
        g0 = root.find("gates")
        if g0 is None:
            g0 = root.find("routes").find("route").find("gates")
        routes.append([tuple(tuple(float(v) for v in g.find(k).text.split()) for k in ("crossing", "left", "right"))
                       for g in g0])
    return routes


def _key(ix, iz):
    return ((ix + (1 << 20)) << 21) | (iz + (1 << 20))


def _lattice(routes):
    """(sorted node keys, weights): road weight at LATTICE nodes, from samples every 0.5 m along each route."""
    keys, wts = [], []
    for gates in routes:
        g = np.array(gates, np.float64)[:, :, [0, 2]]                    # (n, 3 points, xz)
        S, HL, HR, D = [], [], [], []
        for i in range(len(g) - 1):
            c0, c1 = g[i, 0], g[i + 1, 0]
            seg = np.linalg.norm(c1 - c0)
            if seg < 1e-6:
                continue
            m = int(np.ceil(seg / 0.5))
            t = np.arange(m)[:, None] / m
            S.append(c0 * (1 - t) + c1 * t)
            d = (c1 - c0) / seg
            D.append(np.repeat(d[None], m, 0))
            hl = [np.linalg.norm(g[j, 1] - g[j, 0]) for j in (i, i + 1)]
            hr = [np.linalg.norm(g[j, 2] - g[j, 0]) for j in (i, i + 1)]
            HL.append(hl[0] * (1 - t[:, 0]) + hl[1] * t[:, 0]); HR.append(hr[0] * (1 - t[:, 0]) + hr[1] * t[:, 0])
        if not S:
            continue
        S, D, HL, HR = np.concatenate(S), np.concatenate(D), np.concatenate(HL), np.concatenate(HR)
        side = np.stack([-D[:, 1], D[:, 0]], 1)                           # left of travel (x, z) -> (-dz, dx)
        lsign = np.sign(((np.array(gates, np.float64)[0, 1, [0, 2]] - np.array(gates, np.float64)[0, 0, [0, 2]])
                         * side[0]).sum()) or 1.0
        side *= lsign                                                     # points towards the gates' "left"
        reach = np.maximum(HL, HR) + FADE_OUT
        for a in range(0, len(S), 1500):
            s, dd, sd, r = S[a:a + 1500], D[a:a + 1500], side[a:a + 1500], reach[a:a + 1500]
            hl, hr = HL[a:a + 1500], HR[a:a + 1500]
            R = int(np.ceil(r.max() / LATTICE)) + 1
            off = np.arange(-R, R + 1)
            ox, oz = np.meshgrid(off, off, indexing="ij")
            ox, oz = ox.ravel(), oz.ravel()
            ix = np.round(s[:, 0] / LATTICE).astype(np.int64)[:, None] + ox[None]
            iz = np.round(s[:, 1] / LATTICE).astype(np.int64)[:, None] + oz[None]
            px, pz = ix * LATTICE - s[:, :1], iz * LATTICE - s[:, 1:]
            along = px * dd[:, :1] + pz * dd[:, 1:]
            lat = px * sd[:, :1] + pz * sd[:, 1:]
            edge = np.where(lat >= 0, hl[:, None], hr[:, None])
            w = np.clip((edge + FADE_OUT - np.abs(lat)) / (FADE_IN + FADE_OUT), 0.0, 1.0)
            ok = (np.abs(along) <= 0.5) & (w > 0)
            keys.append(_key(ix[ok], iz[ok])); wts.append(w[ok])
    if not keys:
        return np.zeros(0, np.int64), np.zeros(0)
    k, w = np.concatenate(keys), np.concatenate(wts)
    order = np.lexsort((-w, k))
    k, w = k[order], w[order]
    first = np.r_[True, k[1:] != k[:-1]]
    return k[first], w[first]


def road_weight(x, z, routes, lattice=None):
    """0..1 per point: 1 on the road (within the gates), fading to 0 just outside them. Bilinear on the lattice."""
    if routes and isinstance(routes[0][0][0], (int, float)):
        routes = [routes]
    keys, wts = lattice if lattice is not None else _lattice(routes)
    x, z = np.asarray(x, np.float64) / LATTICE, np.asarray(z, np.float64) / LATTICE
    x0, z0 = np.floor(x).astype(np.int64), np.floor(z).astype(np.int64)
    fx, fz = x - x0, z - z0
    out = np.zeros(x.shape)
    for dx, dz, f in ((0, 0, (1 - fx) * (1 - fz)), (1, 0, fx * (1 - fz)), (0, 1, (1 - fx) * fz), (1, 1, fx * fz)):
        k = _key(x0 + dx, z0 + dz)
        i = np.clip(np.searchsorted(keys, k), 0, max(len(keys) - 1, 0))
        hit = (keys[i] == k) if len(keys) else np.zeros(k.shape, bool)
        out += np.where(hit, wts[i] if len(keys) else 0.0, 0.0) * f
    return np.clip(out, 0.0, 1.0)


def _leaf_vertices(d, off):
    nv = abs(struct.unpack_from("<i", d, off + 28)[0])
    bias = struct.unpack_from("<4f", d, off + 0x70)
    scl = struct.unpack_from("<4f", d, off + 0x80)
    v = np.frombuffer(d, np.float32, nv * 4, off + 0x90).reshape(nv, 4)
    return nv, np.stack([bias[0] + v[:, 0] * scl[0], v[:, 1], bias[2] + v[:, 2] * scl[2]], 1)


def jpk_vertices(d):
    """World positions of every collision vertex, leaf by leaf (vertices shared by two leaves appear twice)."""
    return np.concatenate([_leaf_vertices(d, off)[1] for off, _ in _leaves(d)])


def height_bytes(d):
    """Byte offsets of every vertex height (the float at +4 of each 16-byte vertex)."""
    out = set()
    for off, _ in _leaves(d):
        nv = abs(struct.unpack_from("<i", d, off + 28)[0])
        for j in range(nv):
            out.update(range(off + 0x90 + 16 * j + 4, off + 0x90 + 16 * j + 8))
    return out


def bump_jpk(d, routes):
    """Returns (track.jpk with BUMP_BANDS added to road vertex heights, number of vertices moved).

    Every copy of a vertex (leaves share their border vertices) gets the same offset, and no vertex leaves its leaf's
    height range (offsets shrink where they would), so the surface stays seamless and inside the stored bounds."""
    leaves = list(_leaves(d))
    per = [_leaf_vertices(d, off) for off, _ in leaves]
    V = np.concatenate([v for _, v in per])
    lo = np.concatenate([np.full(nv, struct.unpack_from("<f", d, off + 4)[0]) for (off, _), (nv, _) in zip(leaves, per)])
    hi = np.concatenate([np.full(nv, struct.unpack_from("<f", d, off + 16)[0]) for (off, _), (nv, _) in zip(leaves, per)])
    w = road_weight(V[:, 0], V[:, 2], routes)
    dy = bump_height(V[:, 0], V[:, 2]) * w
    _, inv = np.unique(np.round(V[:, [0, 2]], 3), axis=0, return_inverse=True)
    inv = inv.ravel()
    n = inv.max() + 1
    up = np.full(n, np.inf); down = np.full(n, -np.inf)
    np.minimum.at(up, inv, hi - V[:, 1]); np.maximum.at(down, inv, lo - V[:, 1])
    want = np.zeros(n); np.add.at(want, inv, 0); want[inv] = dy            # copies share one bump value
    want = np.clip(want, np.minimum(down, 0), np.maximum(up, 0))
    dy = want[inv]
    out = bytearray(d)
    i = 0
    for (off, _), (nv, _) in zip(leaves, per):
        y = np.frombuffer(d, np.float32, nv * 4, off + 0x90).reshape(nv, 4)[:, 1].astype(np.float64) + dy[i:i + nv]
        a = np.frombuffer(out, np.float32, nv * 4, off + 0x90).reshape(nv, 4)
        a[:, 1] = y.astype(np.float32)
        i += nv
    return bytes(out), int(np.count_nonzero(dy))
