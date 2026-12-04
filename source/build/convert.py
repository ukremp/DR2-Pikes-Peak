"""Converts DR1 Pikes Peak route_0 data into DR2 stage files. Writes only under ./stage. Never touches game folders."""
import collections, json, pathlib, re, struct, sys, xml.etree.ElementTree as ET, zlib
HERE = pathlib.Path(__file__).parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import numpy as np
import nefslib
from nefslib import Archive, DR2
import ptree
from ptree import N, rs, ru
import paths
import ego_formats

CACHE = paths.ROOT / "cache"
STAGE = HERE / "stage"
STAGE.mkdir(exist_ok=True)
D1 = paths.DR1
PP = D1 / "tracks/locations/usa/pikes_peak"
_backup = paths.ROOT / "backup/usa__usa_rally_01.nefs.original"
HOST = _backup if _backup.exists() else DR2 / "locations/usa__usa_rally_01.nefs"
BASE = "tracks/locations/usa/usa_rally_01/"
A = nefslib.open_archive(HOST)
INV = {i["path"]: i for i in A.inventory()}
H = lambda r: nefslib.extract(A, INV[BASE + r])
log = lambda *a: print(*a, flush=True)
report = {}
DR1_ROUTES = ("route_0", "route_2", "route_4", "route_6")


def out(rel, data):
    p = STAGE / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    log(f"  wrote {rel}: {len(data):,} bytes")


def gun(rel):
    d = (PP / rel).read_bytes()
    return zlib.decompress(d, 31) if d[:2] == b"\x1f\x8b" else d


# ---------------------------------------------------------------- shaderpack
def shaderpack():
    c = CACHE / "dr2_shaderpack.pssg"
    if c.exists():
        return c.read_bytes()
    exe = (DR2 / "dirtrally2.exe").read_bytes()
    for m in re.finditer(b"NeFS", exe):
        b0 = m.start()
        if b0 + 0x100 < len(exe) and struct.unpack_from("<I", exe, b0 + 0x68)[0] == 0x20000:
            ar = Archive(exe, b0)
            ar.locate_secondary()
            for i in ar.inventory():
                if i["path"] == "shaderpack/dx11/shaderpack.pssg":
                    d = ar.extract(i, DR2 / "game")
                    c.write_bytes(d)
                    return d
    raise SystemExit("shaderpack not found")


host_bytes = (CACHE / "dr2_tracksplit.pssg").read_bytes()
host_root, host_schema = ptree.parse(host_bytes)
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
    b = (CACHE / "dr1_tracksplit.pssg").read_bytes()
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
    head = 8 + 28 * cnt
    pos = head
    table = struct.pack("<II", 3, cnt)
    body = b""
    for tag, data in secs:
        table += struct.pack("<QQ", pos, len(data)) + tag + struct.pack("<Q", 0)
        body += data
        pos += len(data)
    assert len(table) == head
    log("  sections:", [(t.decode(), len(d)) for t, d in secs])
    out(f"{rt}/resetlines.cqtc", table + body)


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
        for a in range(0, len(p), 32):
            s.append("\t\t<spline>\n")
            for i in range(a, min(a + 33, len(p))):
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
    out("route/objects.ens", b'<?xml version="1.0" encoding="utf-8" standalone="yes"?>\r\n<PSSGFILE version="0.4.0.0beta">\r\n  <PSSGDATABASE creator="CSSGXml">\r\n  </PSSGDATABASE>\r\n</PSSGFILE>\r\n')
    lod = (PP / "lod_overrides.xml").read_bytes()
    lod2, n = re.subn(rb"<defaults ", b'<defaults force_low_lod_tree_dist="470.000000" ', lod, count=1)
    assert n == 1
    out("lod_overrides.xml", lod2)
    t, _ = ptree.parse((CACHE / "dr1_tracksplit.pssg").read_bytes())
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
    for rt in DR1_ROUTES:
        convert_collision(rt)
        convert_resets(rt)
        convert_logic(rt)
    convert_shared_logic()
    strip_objects()
    convert_terrain()
    (STAGE / "convert-report.json").write_text(json.dumps(report, indent=1))
    log("done")
