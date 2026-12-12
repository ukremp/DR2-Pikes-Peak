"""The gravel surface of Pikes Peak: shared pieces of build_gravel.py.

Gravel runs load the stage unchanged except for a few files the plugin (E15) redirects to gravel copies under
GRAVEL_PREFIX inside pikes_frontend.nefs. This module makes those copies:

  collision   route_N/track.jpk with the road's surface codes changed to gravel (remap_jpk). Only the 4-byte
              material codes of each leaf change; geometry, sizes and every other byte stay as they are.
  road look   tracksplit.pssg with the road textures of DiRT Rally's gravel Pikes (pikes_peak_historic_02) in place
              of the tarmac ones, matched by section number (texture_map, substitute). Ids, shaders and geometry stay.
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
