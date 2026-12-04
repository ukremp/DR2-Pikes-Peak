"""Converts DR1 Pikes Peak (routes 0, 2, 4, 6) into DR2 stage files for New England's slots: terrain, roads,
collision, reset walls (Sector 1 REST widened by widen.py), splits and splines, DR1 tree placements with collision
twins, emptied New England objects. Base stage step 2 (build_base.py).

Reads: ROOT/cache (extract_inputs.py cache/: dr1_tracksplit, dr2_tracksplit, dr2_shaderpack), DR1's Pikes Peak
folder and stock New England. Writes only under ROOT/work/base/stage. Never touches game folders."""
import collections, json, pathlib, re, struct, sys, xml.etree.ElementTree as ET, zlib
HERE = pathlib.Path(__file__).parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import numpy as np
import nefslib
from nefslib import DR2
import ptree
from ptree import N, rs, ru
import paths
import ego_formats

CACHE = paths.ROOT / "cache"
STAGE = paths.ROOT / "work" / "base" / "stage"
STAGE.mkdir(parents=True, exist_ok=True)
D1 = paths.DR1
PP = D1 / "tracks/locations/usa/pikes_peak"
HOST = DR2 / "locations/usa__usa_rally_01.nefs"           # stock New England (never modified)
BASE = "tracks/locations/usa/usa_rally_01/"
A = nefslib.open_archive(HOST)
INV = {i["path"]: i for i in A.inventory()}
H = lambda r: nefslib.extract(A, INV[BASE + r])
log = lambda *a: print(*a, flush=True)
report = {}
DR1_ROUTES = ("route_0", "route_2", "route_4", "route_6")
WIDEN_REST = ("route_2",)
# Crowd-reset zones reset the car at once (delay 0). DR1's crowds are not ported yet, so these zones are
# invisible and act as walls about 4-5 m past the road edge. Restore when crowds are converted.
DROP_RESETS = ()   # was (b"CRES",) in build G; user wants CRES kept until crowds are ported


def out(rel, data):
    p = STAGE / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    log(f"  wrote {rel}: {len(data):,} bytes")


def gun(rel):
    d = (PP / rel).read_bytes()
    return zlib.decompress(d, 31) if d[:2] == b"\x1f\x8b" else d


# ---------------------------------------------------------------- shaderpack
def cached(name):
    """A file of ROOT/cache, written (and checked against inputs.json) by extract_inputs.py cache/."""
    c = CACHE / name
    if not c.is_file():
        raise SystemExit(f"{c} missing: run extract_inputs.py cache/ first")
    return c.read_bytes()


def shaderpack():
    return cached("dr2_shaderpack.pssg")


host_bytes = cached("dr2_tracksplit.pssg")
host_root, host_schema = ptree.parse(host_bytes)
# The shader pack is parsed but no output depends on it (pack_groups is unused; validate.py compares against it).
pack_root, _ = ptree.parse(shaderpack())
pack_groups = {g.s("id").lower().replace(".fx", ""): g for g in pack_root.of("SHADERGROUP")}
host_groups = {g.s("id"): g for g in host_root.of("SHADERGROUP")}
DEF_ATTRS = ("name", "type", "format")


def defs_of(g):
    return [(k.s("name"), k.s("type"), k.s("format")) for k in (g.kids or []) if k.t == "SHADERINPUTDEFINITION"]


# Stock tracks embed input lists that differ from the shader pack's, so the engine must
# resolve inputs by name. Use DR2's embedded list where a stock terrain file has one; keep
# DR1's list for shaders that stock terrain files do not embed.
def group_defs(fx, dr1_group=None):
    if fx in host_groups:
        return defs_of(host_groups[fx])
    return defs_of(dr1_group)


template_group = next(iter(host_groups.values()))


def make_group(fx, dr1_group):
    if fx not in host_groups:
        return dr1_group
    if not defs_of(host_groups[fx]):
        return dr1_group
    return host_groups[fx]


def lod_colour():
    src = {n.s("id"): n for n in host_root.of("RENDERDATASOURCE")}
    blocks = {n.s("id"): n for n in host_root.of("DATABLOCK")}
    inst = {n.s("id"): n.s("shaderGroup", "").lstrip("#") for n in host_root.of("SHADERINSTANCE")}
    seen = collections.Counter()
    for r in host_root.of("RENDERSTREAMINSTANCE"):
        if inst.get(r.s("shader", "").lstrip("#")) != "terrain_lod.fx":
            continue
        rds = src[r.kids[0].s("source").lstrip("#")]
        for st in rds.kids:
            if st.t != "RENDERSTREAM":
                continue
            db = blocks[st.s("dataBlock").lstrip("#")]
            ds = [k for k in db.kids if k.t == "DATABLOCKSTREAM"]
            for d in ds:
                if d.s("renderType") == "Color":
                    data = next(k for k in db.kids if k.t == "DATABLOCKDATA").data
                    stride, off = d.u("stride"), d.u("offset")
                    b = bytes(data)
                    for i in range(0, min(len(b), stride * 400), stride):
                        seen[b[i + off:i + off + 4]] += 1
    return seen


lc = lod_colour()
LOD_COLOUR = lc.most_common(1)[0][0] if lc else b"\0\0\0\0"
log(f"  host terrain_lod colour mode {LOD_COLOUR.hex()} of {len(lc)} values")


# ---------------------------------------------------------------- terrain
SRGB = re.compile(r"(_d\.tga$|_cm\.tga$|^low_)", re.I)
GREY = bytes.fromhex("f083ef7bffffffff")


def spec_to_roughness(data):
    """DR1 diffuse alpha is a specular mask (near 0 on rock and dirt); DR2 reads it as roughness
    (stock textures average about 235). Rewrites only the DXT5 alpha blocks, for every mip."""
    a = np.frombuffer(bytes(data), dtype=np.uint8).reshape(-1, 16).copy()
    a0, a1 = a[:, 0].astype(np.int32), a[:, 1].astype(np.int32)
    g = lambda x: np.clip(245 - x, 180, 250)
    bits = np.zeros(len(a), dtype=np.uint64)
    for i in range(6):
        bits |= a[:, 2 + i].astype(np.uint64) << np.uint64(8 * i)
    # Endpoints swap because the mapping is decreasing, so indices must be remapped to match.
    LUT = np.array([1, 0, 7, 6, 5, 4, 3, 2], dtype=np.uint64)
    out = np.zeros(len(a), dtype=np.uint64)
    for i in range(16):
        out |= LUT[(bits >> np.uint64(3 * i)) & np.uint64(7)] << np.uint64(3 * i)
    n0, n1 = g(a1), g(a0)
    eight = (a0 > a1) & (n0 > n1)
    # Anything else becomes a flat block, because the 6-value DXT5 mode has no decreasing equivalent.
    flat = ~eight
    fv = g((a0 + a1) // 2)
    n0 = np.where(flat, fv, n0)
    n1 = np.where(flat, fv, n1)
    out = np.where(flat, np.uint64(0), out)
    a[:, 0], a[:, 1] = n0, n1
    for i in range(6):
        a[:, 2 + i] = ((out >> np.uint64(8 * i)) & np.uint64(255)).astype(np.uint8)
    return a.tobytes()


def diffuse_spec_ids(*roots):
    """Textures bound as TDiffuseSpecMap*; decals and LOD maps keep their alpha."""
    ids = set()
    for root in roots:
        groups = {g.s("id"): [d[0] for d in defs_of(g)] for g in root.of("SHADERGROUP")}
        for si in root.of("SHADERINSTANCE"):
            names = groups[si.s("shaderGroup").lstrip("#")]
            for k in si.kids or []:
                if k.t == "SHADERINPUT" and k.get("texture") is not None and names[k.u("parameterID")].startswith("TDiffuseSpecMap"):
                    ids.add(k.s("texture").split("#")[-1])
    return {i for i in ids if not i.lower().endswith("_n.tga")}


rough_ids = set()


def convert_scene(root, lows=None):
    stats = collections.Counter()
    db_root = root
    libs = {l.s("type"): l for l in db_root.kids if l.t == "LIBRARY"}
    # DR1 colour maps are stored stretched to the full range and restored by these per-texture
    # scale and min values. DR1 applied them in gamma space; DR2's shaders multiply by 2^2.2 in
    # linear space, so keep the colour maps non-sRGB and re-express the remap for linear output.
    scaled = set()
    if "PNTEXTURESCALING" in libs:
        for n in libs["PNTEXTURESCALING"].kids:
            s_ = struct.unpack(">4f", n.get("scale"))
            m_ = struct.unpack(">4f", n.get("min"))
            lo = [max(m, 0.0) ** 2.2 for m in m_[:3]]
            hi = [max(m + s, 0.0) ** 2.2 for m, s in zip(m_[:3], s_[:3])]
            n.set("scale", struct.pack(">4f", *[h - l for h, l in zip(hi, lo)], s_[3]))
            n.set("min", struct.pack(">4f", *lo, m_[3]))
            stats["colour remap converted to linear"] += 1
        for t in root.of("TEXTURE"):
            if any(k.t == "USERDATA" for k in t.kids):
                scaled.add(t.s("id"))
    # shader groups
    groups = {g.s("id"): g for g in root.of("SHADERGROUP")}
    old_defs = {fx: [d[0] for d in defs_of(g)] for fx, g in groups.items()}
    lib = libs["SHADERGROUP"]
    lib.kids = [make_group(fx, g) for fx, g in groups.items()]
    new_defs = {fx: {n: i for i, (n, _, _) in enumerate(group_defs(fx, g) or defs_of(g))} for fx, g in groups.items()}
    stats.update({f"group from DR2 list: {fx}": 1 for fx in groups if fx in host_groups and defs_of(host_groups[fx])})
    stats.update({f"group kept from DR1: {fx}": 1 for fx in groups if not (fx in host_groups and defs_of(host_groups[fx]))})
    lod_tex = None
    for t in root.of("TEXTURE"):
        if re.search(r"_LM\.tga$", t.s("id")):
            lod_tex = t.s("id")
            break
    for si in root.of("SHADERINSTANCE"):
        fx = si.s("shaderGroup").lstrip("#")
        new = []
        have = set()
        if si.kids is None:
            stats[f"instance without inputs: {fx}"] += 1
            continue
        for k in si.kids:
            if k.t != "SHADERINPUT":
                new.append(k)
                continue
            nm = old_defs[fx][k.u("parameterID")]
            if nm not in new_defs[fx]:
                stats[f"input dropped {fx}.{nm}"] += 1
                continue
            k.set("parameterID", ru(new_defs[fx][nm]))
            have.add(nm)
            new.append(k)
        if fx == "terrain_lod.fx" and "TAmbientOcclusion" not in have and lod_tex:
            t = next(k for k in new if k.get("texture") is not None)
            add = N("SHADERINPUT", list(t.attrs), kids=t.kids, data=t.data)
            add.set("parameterID", ru(new_defs[fx]["TAmbientOcclusion"]))
            add.set("texture", rs("#" + lod_tex))
            new.append(add)
            stats["terrain_lod AO input added"] += 1
        new.sort(key=lambda k: k.u("parameterID", 0))
        si.kids = new
        si.set("parameterCount", ru(len(new_defs[fx])))
        si.set("parameterSavedCount", ru(len(new)))
    # textures
    bound = libs.get("RENDERINTERFACEBOUND")
    if lows and bound:
        for i, t in enumerate(bound.kids):
            if t.t == "TEXTURE" and t.s("id") in lows:
                bound.kids[i] = lows[t.s("id")]
                stats["low-res LOD texture restored"] += 1
    for t in root.of("TEXTURE"):
        tid = t.s("id")
        if tid in rough_ids and t.s("texelFormat") == "dxt5":
            d = next(k for k in t.kids if k.t == "TEXTUREIMAGEBLOCK").kids[0]
            d.data = spec_to_roughness(d.data)
            stats["diffuse alpha converted to roughness"] += 1
        if re.search(r"_LM\.tga$", tid):
            d = next(k for k in t.kids if k.t == "TEXTUREIMAGEBLOCK").kids[0]
            assert len(d.data) % 8 == 0
            d.data = GREY * (len(d.data) // 8)
            stats["lightmap set to DR2 flat grey"] += 1
        fmt = t.s("texelFormat")
        if tid not in scaled and SRGB.search(tid) and fmt in ("dxt1", "dxt5"):
            t.set("texelFormat", rs(fmt + "_srgb"))
            stats["texture tagged sRGB"] += 1
        if t.get("arraySize") is None:
            pos = next(i for i, (k, _) in enumerate(t.attrs) if k == "imageBlockCount")
            t.attrs.insert(pos, ("arraySize", ru(1)))
    # missing vertex streams
    inst = {n.s("id"): n.s("shaderGroup", "").lstrip("#") for n in root.of("SHADERINSTANCE")}
    src = {n.s("id"): n for n in root.of("RENDERDATASOURCE")}
    blocks = {n.s("id"): n for n in root.of("DATABLOCK")}
    needs = {}
    for r in root.of("RENDERSTREAMINSTANCE"):
        fx = inst.get(r.s("shader", "").lstrip("#"))
        for k in r.kids:
            if k.t == "RENDERINSTANCESOURCE":
                needs[k.s("source").lstrip("#")] = fx
    counter = 0
    for sid, fx in needs.items():
        if fx not in ("terrain_lod.fx", "decal_ao.fx"):
            continue
        rds = src[sid]
        first = next(k for k in rds.kids if k.t == "RENDERSTREAM")
        ne = blocks[first.s("dataBlock").lstrip("#")].u("elementCount")
        counter += 1
        bid = f"pikes_extra_{counter}"
        if fx == "terrain_lod.fx":
            rec = LOD_COLOUR + struct.pack(">HHHH", 0, 0x3C00, 0, 0x3C00)
            spec = [("Color", "uint_color_argb", 0), ("Normal", "half4", 4)]
            stride = 12
        else:
            rec = struct.pack(">HH", 0x3C00, 0x3C00)
            spec = [("ST", "half2", 0)]
            stride = 4
        streams = [N("DATABLOCKSTREAM", [("renderType", rs(rt)), ("dataType", rs(dt)), ("offset", ru(off)), ("stride", ru(stride))], data=b"") for rt, dt, off in spec]
        bound.kids.append(N("DATABLOCK", [("streamCount", ru(len(spec))), ("size", ru(ne * stride)), ("elementCount", ru(ne)), ("id", rs(bid))],
                            kids=streams + [N("DATABLOCKDATA", [], data=rec * ne)]))
        for j in range(len(spec)):
            rds.kids.append(N("RENDERSTREAM", [("dataBlock", rs("#" + bid)), ("subStream", ru(j)), ("id", rs(f"{bid}_s{j}"))], data=b""))
        rds.set("streamCount", ru(sum(1 for k in rds.kids if k.t == "RENDERSTREAM")))
        stats[f"streams added for {fx}"] += 1
    return stats


def convert_terrain():
    log("terrain:")
    lm, _ = ptree.parse(zlib.decompress((PP / "route_0/terrain_lm_day.pssg").read_bytes(), 31))
    lows = {t.s("id"): t for t in lm.of("TEXTURE") if t.s("id").startswith("low_")}
    log(f"  {len(lows)} low-res LOD textures from route_0 day set")
    b = cached("dr1_tracksplit.pssg")
    root, _ = ptree.parse(b)
    route_roots = [ptree.parse(gun(f"{rt}/routesplit.pssg"))[0] for rt in DR1_ROUTES if (PP / rt / "routesplit.pssg").exists()]
    rough_ids.update(diffuse_spec_ids(root, *route_roots))
    log(f"  {len(rough_ids)} diffuse textures get roughness alpha")
    st = convert_scene(root, lows)
    log("  tracksplit:", dict(st))
    report["tracksplit"] = dict(st)
    out("tracksplit.pssg", ptree.serialize(root, host_schema))
    for rt in DR1_ROUTES:
        convert_grids(rt)
        if not (PP / rt / "routesplit.pssg").exists():
            log(f"  {rt}: no routesplit in DR1, its road is all in tracksplit")
            continue
        root, _ = ptree.parse(gun(f"{rt}/routesplit.pssg"))
        st = convert_scene(root)
        report[f"routesplit {rt}"] = dict(st)
        out(f"{rt}/routesplit.pssg", ptree.serialize(root, host_schema))


def convert_grids(rt):
    root, _ = ptree.parse(gun(f"{rt}/grids.pssg"))
    rn = root.of("ROOTNODE")[0]
    start = next(k for k in rn.kids if k.t == "NODE" and k.s("id").startswith("grid_start_standing"))
    start.set("id", rs("grid_start_standing_0"))
    start.set("nickname", rs("grid_start_standing_0"))

    def clone(n, name, tag):
        attrs = list(n.attrs)
        c = N(n.t, attrs, kids=[clone(k, name, tag) for k in n.kids] if n.kids is not None else None, data=n.data)
        if n is start:
            c.set("id", rs(name))
            c.set("nickname", rs(name))
        elif n.get("id") is not None:
            c.set("id", rs(f"{n.s('id')}!{tag}"))
        return c

    for i, name in enumerate(("grid_retirement_0", "grid_retirement_1", "grid_retirement_2", "grid_retirement_4", "grid_compound_5#5", "grid_podium_0"), 1):
        rn.kids.append(clone(start, name, f"p{i}"))
    out(f"{rt}/grids.pssg", ptree.serialize(root, host_schema))
    log(f"  {rt} grid nodes:", [k.s("id") for k in rn.kids if k.t == "NODE"])


# ---------------------------------------------------------------- collision
def convert_collision(rt):
    log(f"collision {rt}:")
    d = (PP / rt / "track.jpk").read_bytes()
    n = struct.unpack_from("<I", d, 8)[0]
    names_at = struct.unpack_from("<I", d, 0x14)[0]
    first_data = min(struct.unpack_from("<I", d, 0x20 + k * 32 + 8)[0] for k in range(n))
    names = d[names_at:first_data]
    names = names.rstrip(b"\0") + b"\0"
    leaves = []
    verts = 0
    for k in range(n):
        nm, sz, off, _ = struct.unpack_from("<IIII", d, 0x20 + k * 32)
        name = d[nm:d.index(b"\0", nm)]
        blob = d[off:off + sz]
        if name == b"qt.info":
            leaves.append((nm, blob))
            continue
        nt, nv, nmat, voff, s2, toff, s4 = struct.unpack_from("<iiiiiii", blob, 24)
        assert nmat == 8 and voff == 0x54 and nt < 0 and nv < 0, name
        nt, nv = -nt, -nv
        bb = np.array(struct.unpack_from("<6f", blob, 0), dtype=np.float64)
        raw = np.frombuffer(blob, dtype=np.uint8, count=nv * 8, offset=voff).reshape(-1, 8).astype(np.float64)
        fx = (raw[:, 0] * 65536 + raw[:, 1] * 256 + raw[:, 2]) * 5.9604645e-08
        fy = (raw[:, 3] * 256 + raw[:, 4]) * 1.5258789e-05
        fz = (raw[:, 5] * 65536 + raw[:, 6] * 256 + raw[:, 7]) * 5.9604645e-08
        v = np.zeros((nv, 4), dtype="<f4")
        v[:, 0] = fx
        v[:, 1] = bb[1] + fy * (bb[4] - bb[1])
        v[:, 2] = fz
        new_voff = 0x90
        new_s2 = new_voff + nv * 16
        delta = new_s2 - s2
        hdr = bytearray(blob[:24])
        hdr += struct.pack("<iiiiiii", nt, nv, 8, new_voff, new_s2, toff + delta, s4 + delta)
        hdr += blob[0x34:0x54]
        hdr += bytes(12) + b"VCQT" + struct.pack("<III", 1, 0, 0)
        hdr += struct.pack("<8f", bb[0], 0, bb[2], 1, bb[3] - bb[0], 1, bb[5] - bb[2], 1)
        assert len(hdr) == 0x90
        leaves.append((nm, bytes(hdr) + v.tobytes() + blob[s2:]))
        verts += nv
    # layout: same table and names, data re-packed on 16-byte boundaries
    table_end = 0x20 + n * 32
    assert names_at == table_end
    data_at = (names_at + len(names) + 15) & ~15
    outb = bytearray(d[:names_at]) + names
    outb += bytes(data_at - len(outb))
    cursor = data_at
    new_names_at = names_at
    for k, (nm, blob) in enumerate(leaves):
        struct.pack_into("<IIII", outb, 0x20 + k * 32, nm, len(blob), cursor, len(blob))
        outb += blob
        pad = (-len(blob)) % 16
        outb += bytes(pad)
        cursor += len(blob) + pad
    log(f"  {len(leaves)} leaves, {verts:,} vertices re-encoded")
    report["collision"] = dict(leaves=len(leaves), vertices=verts)
    out(f"{rt}/track.jpk", bytes(outb))


def convert_resets(rt):
    log(f"reset lines {rt}:")
    b = (PP / rt / "resetlines.cqtc").read_bytes()
    ver, cnt = struct.unpack_from("<II", b, 0)
    assert ver == 1
    secs = []
    o = 8
    for _ in range(cnt):
        off, size = struct.unpack_from("<QQ", b, o)
        secs.append((b[o + 16:o + 20], b[off:off + size]))
        o += 20
    dropped = [t.decode() for t, _ in secs if t in DROP_RESETS]
    secs = [x for x in secs if x[0] not in DROP_RESETS]
    cnt = len(secs)
    head = 8 + 28 * cnt
    pos = head
    table = struct.pack("<II", 3, cnt)
    body = b""
    for tag, data in secs:
        table += struct.pack("<QQ", pos, len(data)) + tag + struct.pack("<Q", 0)
        body += data
        pos += len(data)
    assert len(table) == head
    log("  sections:", [(t.decode(), len(d)) for t, d in secs], "dropped:", dropped)
    out(f"{rt}/resetlines.cqtc", table + body)
    if rt in WIDEN_REST:
        # Hancock Creek Burst: REST pushed to at least half the tree belt and 8 m past the first trees,
        # capped 8 m inside the ground mesh. See widen.py.
        import widen
        widen.apply(rt)


# ---------------------------------------------------------------- route logic
def convert_logic(rt):
    log(f"route logic {rt}:")
    root = ego_formats.read_xml((PP / rt / "progress_track.xml").read_bytes())
    gates = root.find("gates")
    lines = ET.Element("lines", {"num_lines": "1"})
    ET.SubElement(lines, "line")
    kids = list(root)
    root.insert(kids.index(gates) + 1, lines)
    out(f"{rt}/progress_track.xml", ego_formats.write_bin_xml(root))
    for n in ("ai_track.xml", "replay_camera_config.xml", "track.vis", "barrierlines.cqtc", "boundarylines.cqtc", "cameralines.cqtc"):
        # Only DR1's route_0 ships the barrier, boundary and camera line files.
        if (PP / rt / n).exists():
            out(f"{rt}/{n}", (PP / rt / n).read_bytes())
    # spline from the progress gates
    pts = {"c": [], "l": [], "r": []}
    for g in gates:
        for tag, key in (("crossing", "c"), ("left", "l"), ("right", "r")):
            pts[key].append(tuple(float(x) for x in g.find(tag).text.split()))
    c, l, r = (np.array(pts[k]) for k in "clr")

    def spline_xml(tag, p):
        f = np.gradient(p, axis=0)
        f /= (np.linalg.norm(f, axis=1, keepdims=True) + 1e-9)
        s = [f"\t<{tag}>\n"]
        # FUN_14081ed50 throws "vector<T> too long" on a spline with fewer than 3 points, so the
        # final piece borrows points from the one before it. Pieces share their end point.
        starts = list(range(0, len(p) - 1, 32))
        if len(starts) > 1 and len(p) - starts[-1] < 4:
            starts[-1] = len(p) - 4
        for n, a in enumerate(starts):
            stop = starts[n + 1] + 1 if n + 1 < len(starts) else len(p)
            s.append("\t\t<spline>\n")
            for i in range(a, stop):
                s.append(f'\t\t\t<cp posX="{p[i,0]:.6f}" posY="{p[i,1]:.6f}" posZ="{p[i,2]:.6f}" forX="{f[i,0]:.6f}" forY="{f[i,1]:.6f}" forZ="{f[i,2]:.6f}" upX="0.000000" upY="1.000000" upZ="0.000000" />\n')
            s.append("\t\t</spline>\n")
        s.append(f"\t</{tag}>\n")
        return "".join(s)

    x = ['<?xml version="1.0" encoding="UTF-8" ?>\n<TrackSplines version="2">\n\t<Settings falloff="1.000000" />\n']
    for name, p in (("Central", c), ("Left", l), ("Right", r), ("CentreLeft", (c + l) / 2), ("CentreRight", (c + r) / 2)):
        x.append(spline_xml(name + "SplineOriginal", p))
        x.append(spline_xml(name + "SplineMaxDeformed", p))
    x.append("</TrackSplines>\n")
    out(f"{rt}/track_spline.xml", "".join(x).encode())


def convert_shared_logic():
    log("shared logic:")
    # co-driver: keep the host structure with a single opening call
    for rt in range(6):
        rel = f"route_{rt}/usa_rally_01_codriver_1_pro_{rt}_data.xml"
        cr = ego_formats.read_xml(H(rel))
        calls = cr.find("codriver_calls")
        for extra in list(calls)[1:]:
            calls.remove(extra)
        out(rel, ego_formats.write_bin_xml(cr))
    # per-route objects.ens (tree collision entities) is written by convert_trees
    if False: out("route/objects.ens", b'<?xml version="1.0" encoding="utf-8" standalone="yes"?>\r\n<PSSGFILE version="0.4.0.0beta">\r\n  <PSSGDATABASE creator="CSSGXml">\r\n  </PSSGDATABASE>\r\n</PSSGFILE>\r\n')
    lod = (PP / "lod_overrides.xml").read_bytes()
    lod2, n = re.subn(rb"<defaults ", b'<defaults force_low_lod_tree_dist="470.000000" ', lod, count=1)
    assert n == 1
    out("lod_overrides.xml", lod2)
    t, _ = ptree.parse(cached("dr1_tracksplit.pssg"))
    ids = sorted(n.s("id") for n in t.of("TEXTURE") if re.search(r"_LM\.tga$", n.s("id")))
    out("lightmap_list.xml", ("<light_map_list>\n" + "".join(f'  <light_map index="{i}" name="{x}" />\n' for i, x in enumerate(ids)) + "</light_map_list>\n").encode())


def strip_objects():
    log("objects:")
    def strip(data):
        root, sc = ptree.parse(data)
        removed = 0
        for rn in root.of("ROOTNODE"):
            keep = [k for k in rn.kids if k.t in ("TRANSFORM", "BOUNDINGBOX")]
            removed += len(rn.kids) - len(keep)
            rn.kids = keep
        return ptree.serialize(root, sc), removed
    d, r = strip(H("objects.pssg"))
    log(f"  objects.pssg: removed {r} scene branches")
    out("objects.pssg", d)
    d, r = strip(H("route_0/route_objects.pssg"))
    log(f"  route_objects.pssg: removed {r} scene branches")
    out("route/route_objects.pssg", d)


# ---------------------------------------------------------------- trees
# DR1 Pikes species stand in as DR2 New England models of the same role and similar size.
TREE_POOLS = {
    "conifer_small": ["usa_dougfir_full_01_a", "usa_dougfir_full_02_a"],
    "conifer": ["douglas_fir_01_a", "douglas_fir_01_b", "douglas_fir_02_a", "douglas_fir_02_b", "douglas_fir_02_c"],
    "decid": ["birch_02_a_aut_b", "birch_02_b_aut_b", "birch_02_c_aut_b", "birch_02_d_aut_b"],
    "bush": ["poplar_bush_01_a_aut", "poplar_bush_01_b_aut", "hawthorn_bush_01_a_aut", "hawthorn_bush_01_b_aut"],
}
TREE_REC = struct.Struct("<II9f3fIfIIIIIffI")      # DR2, 96 bytes
DR1_TREE = struct.Struct("<II9f3fIfIIII")          # DR1, 80 bytes


# Stock DR2 trees near the road have a twin entity in route_N/objects.ens: same model name (an entity type in
# route_objecttypes.pssg), same transform, instance_tag equal to the trees.bin unique id (+72). The entity
# gives the tree its collision; trees.bin only draws it. Stock entity trees reach about 26 m (p95) from
# the road; walls here reach about 38 m, so 45 m covers every tree a car can touch.
TREE_ENTITY_RANGE = 45.0


def tree_entities(ents):
    nl, t = "\r\n", "\t"
    x = ['<?xml version="1.0" encoding="utf-8" standalone="yes"?>' + nl, '<PSSGFILE version="0.4.0.0beta">' + nl,
         t + '<PSSGDATABASE creator="CSSGXml">' + nl]
    for name, k, m, pos, tag in ents:
        v = [m[0], m[1], m[2], 0.0, m[3], m[4], m[5], 0.0, m[6], m[7], m[8], 0.0, pos[0], pos[1], pos[2], 1.0]
        x.append(2 * t + f'<TEMPLATEBASICENTITYINSTANCE id="{name}_pp{k}" uri="route_objecttypes.pssg#{name}" instance_tag="{tag}" layer_mask="0">' + nl)
        x.append(3 * t + "<TEMPLATETRANSFORM>" + " ".join(format(float(a), ".9g") for a in v) + " </TEMPLATETRANSFORM>" + nl)
        x.append(2 * t + "</TEMPLATEBASICENTITYINSTANCE>" + nl)
    x.append(t + "</PSSGDATABASE>" + nl + "</PSSGFILE>" + nl)
    return "".join(x).encode("utf8")


def _mix(*v):
    h = 2166136261
    for x in v:
        for b in struct.pack("<f", x) if isinstance(x, float) else struct.pack("<I", x & 0xFFFFFFFF):
            h = ((h ^ b) * 16777619) & 0xFFFFFFFF
    return h


def _read_dr1_trees(b):
    assert struct.unpack_from("<3I", b, 0) == (0, 12, 1)
    ntypes, ninst, _, types_at, ntypes2, inst_at, ninst2 = struct.unpack_from("<7I", b, 36)
    assert (ntypes, ninst) == (ntypes2, ninst2) and types_at == 64 and inst_at == 64 + 40 * ntypes
    types = []
    for i in range(ntypes):
        p, idx, *bb, _z, _c = struct.unpack_from("<II6fII", b, 64 + 40 * i)
        assert idx == i
        types.append((b[p:b.index(b"\0", p)].decode(), bb))
    inst = [DR1_TREE.unpack_from(b, inst_at + 80 * k) for k in range(ninst)]
    return types, inst


def convert_trees():
    log("trees:")
    refs_raw = H("trees_references.xml")
    refs = {m.group(2): (int(m.group(1)), float(m.group(3).split()[1]))
            for m in re.finditer(rb'reference_id="(\d+)" filename="([^"]+)"[^>]*?bounds_max="([^"]+)"', refs_raw)}
    refs = {k.decode(): v for k, v in refs.items()}
    stock = H("route_0/trees.bin")
    head = bytearray(stock[:72])
    n_stock = (len(stock) - 72) // 96
    templates = collections.defaultdict(list)
    for k in range(n_stock):
        r = TREE_REC.unpack_from(stock, 72 + 96 * k)
        templates[r[0]].append(r)
    for pool in TREE_POOLS.values():
        for name in pool:
            assert name in refs and templates[refs[name][0]], name
    per_route = {}
    for rt in DR1_ROUTES:
        types, inst = _read_dr1_trees((PP / rt / "trees.bin").read_bytes())
        # DR1's track.vis lists every DR1 placement in its tree category (header +0x40, slot 3), and stock
        # DR2 trees with flag 0 use field 4 as their index there. So every DR1 instance keeps its own index,
        # flag 0, and the 500 m distant-forest tiles, which were baked for DR1's terrain, become hidden
        # placeholders so that no index points past the end of the file.
        out_recs, skipped, ents = [], collections.Counter(), []
        gates = ego_formats.read_xml((PP / rt / "progress_track.xml").read_bytes()).find("gates")
        road = np.array([[float(x) for x in g.find("crossing").text.split()] for g in gates])[:, [0, 2]]
        hidden_id = refs[TREE_POOLS["bush"][0]][0]
        for k, r in enumerate(inst):
            name, bb = types[r[0]]
            pos = r[11:14]
            if "dist" in name:
                skipped[name.split("_01")[0]] += 1
                tpl = templates[hidden_id][0]
                out_recs.append([hidden_id, k, 0.01, 0.0, 0.0, 0.0, 0.01, 0.0, 0.0, 0.0, 0.01, pos[0], -90.0, pos[2]]
                                + list(tpl[14:16]) + [0, 0, 56 + k, 0, 0] + list(tpl[21:24]))
                continue
            m = list(r[2:11])
            sy = (m[3] ** 2 + m[4] ** 2 + m[5] ** 2) ** 0.5
            height = sy * bb[4]
            if "fir" in name or "pine" in name:
                pool = TREE_POOLS["conifer_small" if height < 14.0 else "conifer"]
            elif "decid" in name:
                pool = TREE_POOLS["bush" if height < 6.0 else "decid"]
            else:
                raise ValueError(f"unmapped DR1 tree type {name}")
            h = _mix(k, *pos)
            target = pool[h % len(pool)]
            ref_id, ref_h = refs[target]
            scale = min(max(height / ref_h, 0.3), 2.0)
            f = scale / sy
            tpl = templates[ref_id][(h >> 8) % len(templates[ref_id])]
            out_recs.append([ref_id, k] + [x * f for x in m] + list(pos) + list(tpl[14:16]) + [0, 0, 56 + k, 0, 0] + list(tpl[21:24]))
            if np.sqrt(((road - (pos[0], pos[2])) ** 2).sum(1)).min() < TREE_ENTITY_RANGE:
                ents.append((target, k, [x * f for x in m], pos, 56 + k))
        out_recs.sort(key=lambda rec: (rec[0], rec[1]))
        flagged = sum(1 for rec in out_recs if rec[16] == 1)
        h2 = bytearray(head)
        ymax = max(rec[12] for rec in out_recs) + 50.0
        struct.pack_into("<f", h2, 36, max(ymax, struct.unpack_from("<f", head, 36)[0]))
        struct.pack_into("<IIII", h2, 48, len(out_recs), 0, flagged, 72)
        struct.pack_into("<II", h2, 64, 0, len(out_recs))
        body = b"".join(TREE_REC.pack(*rec) for rec in out_recs)
        out(f"{rt}/trees.bin", bytes(h2) + body)
        per_route[rt] = collections.Counter(rec[0] for rec in out_recs)
        log(f"  {rt}: {len(out_recs):,} trees from DR1, {sum(skipped.values())} distant tiles skipped, by model:",
            dict(collections.Counter(next(n for n, v in refs.items() if v[0] == rec[0]) for rec in out_recs).most_common()))
        report[f"trees_{rt}"] = len(out_recs)
        out(f"{rt}/objects.ens", tree_entities(ents))
        log(f"  {rt}: {len(ents):,} tree collision entities within {TREE_ENTITY_RANGE:.0f} m of the road")
        report[f"tree_entities_{rt}"] = len(ents)
    # instance pools are sized from trees_references.xml; stock uses 6 x the per-route count
    slot_routes = ["route_0", "route_0", "route_2", "route_4", "route_6", "route_2"]
    need = collections.Counter()
    for rt in slot_routes:
        for ref_id, c in per_route[rt].items():
            need[ref_id] = max(need[ref_id], 6 * c)
    def bump(m):
        ref_id, cur = int(m.group(1)), int(m.group(3))
        return m.group(0) if need[ref_id] <= cur else m.group(0)[:m.start(3) - m.start(0)] + str(need[ref_id]).encode() + b'"'
    new_refs, n = re.subn(rb'reference_id="(\d+)"([^>]*?)max_instances="(\d+)"', bump, refs_raw)
    assert n == len(refs)
    out("trees_references.xml", new_refs)


def empty_placements():
    """Zero instance counts while keeping the blocks that FUN_140ab2b00 and FUN_140ab0770 dereference."""
    log("placements:")
    t = bytearray(H("route_0/trees.bin"))
    assert struct.unpack_from("<4I", t, 0) == (0, 16, 0, 1)
    count = struct.unpack_from("<I", t, 48)[0]
    assert (len(t) - 72) % 96 == 0 and struct.unpack_from("<I", t, 68)[0] == count and struct.unpack_from("<Q", t, 60)[0] == 72
    log(f"  trees: {count:,} instances removed")
    for o in (48, 56, 68):
        struct.pack_into("<I", t, o, 0)
    out("route/trees.bin", bytes(t[:72 + 96]))
    o_ = bytearray(H("route_0/ornaments.bin"))
    assert struct.unpack_from("<10I", o_, 0) == (0, 40, 0, 1, 92, 0, 1, 124, 0, 1)
    n_inst, n_refs, tail = struct.unpack_from("<I", o_, 72)[0], struct.unpack_from("<I", o_, 88)[0], struct.unpack_from("<I", o_, 100)[0]
    assert struct.unpack_from("<Q", o_, 80)[0] == 140 and struct.unpack_from("<Q", o_, 112)[0] == tail and struct.unpack_from("<Q", o_, 128)[0] == tail
    assert struct.unpack_from("<I", o_, 108)[0] == 0
    log(f"  ornaments: {n_inst:,} instances and {n_refs:,} references removed")
    struct.pack_into("<I", o_, 72, 0)      # block A: instance count
    struct.pack_into("<I", o_, 88, 0)      # block A: list count
    struct.pack_into("<Q", o_, 100, 140)   # block B: first list
    struct.pack_into("<Q", o_, 112, 140)   # block B: second list
    struct.pack_into("<I", o_, 124, 0)     # block C: group tag
    struct.pack_into("<Q", o_, 128, 140)   # block C: list
    struct.pack_into("<I", o_, 136, 0)     # block C: list count
    out("route/ornaments.bin", bytes(o_[:140]) + bytes(16))
    # Lights hang off ornament ids, so they go with the ornaments.
    out("route/light_placement.xml", b"<light_placement>\r\n</light_placement>\r\n")
    # New England's lakes and rivers would otherwise float at their old coordinates.
    log("  water patches removed:", re.findall(rb'uri="([^"]+)"', H("niwater.xml")))
    out("niwater.xml", (PP / "route_0/niwater.xml").read_bytes())


if __name__ == "__main__":
    empty_placements()
    convert_trees()          # before resets: widen.py reads the converted trees
    for rt in DR1_ROUTES:
        convert_collision(rt)
        convert_resets(rt)
        convert_logic(rt)
    convert_shared_logic()
    strip_objects()
    convert_terrain()
    (STAGE / "convert-report.json").write_text(json.dumps(report, indent=1))
    log("done")
