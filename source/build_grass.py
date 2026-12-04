"""Converts DR1 Pikes Peak ground cover (grass billboards) to DR2's format. Writes work/grass/:

  ground_cover.pssg  DR1's 8 grass types / 58 billboard variants and its 4096x2048 billboard atlas, rewritten to
                     DR2's schema (from New England's ground_cover.pssg):
                       - vertex data interleaved the DR2 way (one block: Vertex float3 + ST float2, stride 20;
                         DR1 had two blocks, ST as float3 with z = 0)
                       - DR2's ground_cover_foliage_billboard.fx group (7 inputs: diffuse, surface, normal maps);
                         DR1's atlas has no surface or normal maps, so both get small uniform textures holding the
                         average of New England's maps
                       - DR1's USERDATA/PNSTRING (per-type "scale,variation,?" strings) dropped; the values go into
                         ground_cover.xml instead
  ground_cover.xml   DR2-style type list for DR1's types and variants; spacing/deviation/noise per type taken from
                     New England's same-numbered type, scale range from DR1's strings
  report.json

Sources: DR1 tracks/locations/usa/pikes_peak/ground_cover.pssg (gzip), work/grass_crowd/dr2/ground_cover.{pssg,xml}.
Never writes game files.
"""
import gzip, json, pathlib, re, struct, sys, xml.etree.ElementTree as ET
import numpy as np
HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import ptree   # noqa: E402
from ptree import N, rs, ru   # noqa: E402

import paths   # noqa: E402
POC = paths.ROOT
DR1 = paths.DR1 / "tracks/locations/usa/pikes_peak/ground_cover.pssg"
DR2 = POC / "work" / "grass_crowd" / "dr2"
OUT = POC / "work" / "grass"
SHADER = "pikes_peak_01_gc_billboard"
TEX_S, TEX_N = "pp_gc_billboard_s.tga", "pp_gc_billboard_n.tga"


def clone(n):
    return N(n.t, list(n.attrs), None if n.kids is None else [clone(k) for k in n.kids],
             None if n.data is None else bytes(n.data))


def libs(root):
    return {l.s("type"): l for l in root.kids if l.t == "LIBRARY"}


def mean_block(tex, fmt):
    """One 4x4 block holding the average of a DXT1/DXT5 texture's top mip (endpoint average, fine for a mean)."""
    data = bytes(tex.of("TEXTUREIMAGEBLOCKDATA")[0].data)
    w, h = tex.u("width"), tex.u("height")
    bs = 8 if fmt == "dxt1" else 16
    top = np.frombuffer(data[: (w // 4) * (h // 4) * bs], dtype=np.uint8).reshape(-1, bs)
    col = top[:, bs - 8:]
    c = np.concatenate([col[:, 0:2].copy().view("<u2"), col[:, 2:4].copy().view("<u2")], axis=1).astype(np.float64)
    r = ((c.astype(np.int64) >> 11) & 31).mean() / 31
    g = ((c.astype(np.int64) >> 5) & 63).mean() / 63
    b = (c.astype(np.int64) & 31).mean() / 31
    c565 = (round(r * 31) << 11) | (round(g * 63) << 5) | round(b * 31)
    colour = struct.pack("<HHI", c565, c565, 0)
    rgb = (round(r * 255), round(g * 255), round(b * 255))
    if fmt == "dxt1":
        return colour, rgb, None
    a = top[:, 0:2].astype(np.float64).mean()
    a8 = round(a)
    return bytes([a8, a8]) + bytes(6) + colour, rgb, a8


def small_texture(template, new_id, fmt):
    block, rgb, a = mean_block(template, fmt)
    t = clone(template)
    t.set("width", ru(4)); t.set("height", ru(4)); t.set("numberMipMapLevels", ru(1)); t.set("id", rs(new_id))
    ib = t.of("TEXTUREIMAGEBLOCK")[0]
    ib.set("size", ru(len(block)))
    ib.of("TEXTUREIMAGEBLOCKDATA")[0].data = block
    return t, dict(rgb=rgb, alpha=a, format=fmt)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    rep = {}
    d1, _ = ptree.parse(gzip.decompress(DR1.read_bytes()))
    d2, schema = ptree.parse((DR2 / "ground_cover.pssg").read_bytes())
    L1, L2 = libs(d1), libs(d2)

    # ---- per-type DR1 strings (USERDATA object -> PNSTRING), then drop USERDATA/PNSTRING
    pn = {n.s("id"): bytes(n.of("DATA")[0].data).rstrip(b"\0").decode() for n in L1["PNSTRING"].kids}
    types = {}
    for node in L1["NODE"].of("NODE"):
        m = re.fullmatch(r"type_(\d\d)", node.s("id") or "")
        if not m:
            continue
        ud = [k for k in node.kids if k.t == "USERDATA"]
        s = pn.get(ud[0].s("object").lstrip("#"), "") if ud else ""
        variants = sorted(k.s("id") for k in node.kids if k.t == "RENDERNODE")
        types[int(m.group(1))] = dict(params=s, variants=variants)
    rep["dr1_types"] = types
    d1.kids = [l for l in d1.kids if not (l.t == "LIBRARY" and l.s("type") == "PNSTRING")]
    for n in d1.walk():
        if n.kids:
            n.kids = [k for k in n.kids if k.t != "USERDATA"]

    # ---- interleave vertex data: [Vertex float3 block, ST float3 block] -> one block, stride 20
    blocks = {}
    for n in d1.walk():
        if n.t == "DATABLOCK":
            blocks[n.s("id")] = n
    v2 = next(b for b in d2.of("DATABLOCK") if b.u("streamCount") == 2)
    dbs_v, dbs_st = [clone(k) for k in v2.kids if k.t == "DATABLOCKSTREAM"]
    merged, dropped = 0, set()
    for src in d1.of("RENDERDATASOURCE"):
        rss = [k for k in src.kids if k.t == "RENDERSTREAM"]
        assert len(rss) == 2, src.s("id")
        bv, bst = (blocks[r.s("dataBlock").lstrip("#")] for r in rss)
        sv = bv.of("DATABLOCKSTREAM")[0]; sst = bst.of("DATABLOCKSTREAM")[0]
        assert (sv.s("renderType"), sv.s("dataType"), sst.s("renderType"), sst.s("dataType")) == \
            ("Vertex", "float3", "ST", "float3"), src.s("id")
        cnt = bv.u("elementCount"); assert bst.u("elementCount") == cnt
        pv = np.frombuffer(bytes(bv.of("DATABLOCKDATA")[0].data), ">f4").reshape(cnt, 3)
        pt = np.frombuffer(bytes(bst.of("DATABLOCKDATA")[0].data), ">f4").reshape(cnt, 3)
        assert not pt[:, 2].any()
        data = np.concatenate([pv, pt[:, :2]], axis=1).astype(">f4").tobytes()
        bv.set("streamCount", ru(2)); bv.set("size", ru(len(data)))
        bv.kids = [clone(dbs_v), clone(dbs_st), N("DATABLOCKDATA", [], None, data)]
        for i, r in enumerate(rss):
            r.set("dataBlock", rs("#" + bv.s("id"))); r.set("subStream", ru(i))
        dropped.add(bst.s("id")); merged += 1
    for lib in d1.kids:
        if lib.kids:
            lib.kids = [k for k in lib.kids if not (k.t == "DATABLOCK" and k.s("id") in dropped)]
    rep["vertex_blocks_merged"] = merged

    # ---- shader group and instance
    g2 = next(g for g in L2["SHADERGROUP"].kids if g.s("id") == "ground_cover_foliage_billboard.fx")
    L1["SHADERGROUP"].kids = [clone(g2)]
    pid = {k.s("name"): i for i, k in enumerate(k for k in g2.kids if k.t == "SHADERINPUTDEFINITION")}
    (si,) = L1["SHADERINSTANCE"].kids
    assert si.s("id") == SHADER
    (inp,) = [k for k in si.kids if k.t == "SHADERINPUT"]
    diffuse = inp.s("texture")
    ins = []
    for name, tex in (("TDiffuseAlphaMap", diffuse), ("TSurfaceMap", "#" + TEX_S), ("TNormalMap", "#" + TEX_N)):
        k = clone(inp); k.set("parameterID", ru(pid[name])); k.set("texture", rs(tex)); ins.append(k)
    si.kids = [k for k in si.kids if k.t != "SHADERINPUT"] + ins
    si.set("parameterCount", ru(len(pid))); si.set("parameterSavedCount", ru(len(ins)))

    # ---- textures: DR1 atlas as sRGB (DR2's own atlas is BC7_srgb), plus uniform surface/normal maps
    bound = L1["RENDERINTERFACEBOUND"]
    (t1,) = [t for t in bound.kids if t.t == "TEXTURE"]
    assert "#" + t1.s("id") == diffuse and t1.s("texelFormat") == "dxt5"
    t1.set("texelFormat", rs("dxt5_srgb"))
    attrs = []
    for k, v in t1.attrs:
        if k == "imageBlockCount":
            attrs.append(("arraySize", ru(1)))
        attrs.append((k, v))
    t1.attrs = attrs
    tex2 = {t.s("id"): t for t in L2["RENDERINTERFACEBOUND"].kids if t.t == "TEXTURE"}
    ts, rep["surface_map"] = small_texture(tex2["gc_billboard_s.tga"], TEX_S, "dxt1")
    tn, rep["normal_map_average"] = small_texture(tex2["gc_billboard_n.tga"], TEX_N, "dxt5")
    # DR2's normal maps are DXT5nm-style (X in alpha, Y in green, R = 255, B = 0): use a flat normal
    c565 = (31 << 11) | (32 << 5)
    flat = bytes([128, 128]) + bytes(6) + struct.pack("<HHI", c565, c565, 0)
    tn.of("TEXTUREIMAGEBLOCKDATA")[0].data = flat
    rep["normal_map"] = "flat (x 0.5, y 0.5)"
    bound.kids.extend([ts, tn])

    # ---- write and re-read
    out = ptree.serialize(d1, schema)
    (OUT / "ground_cover.pssg").write_bytes(out)
    chk, _ = ptree.parse(out)
    rep["pssg_bytes"] = len(out)
    rep["rendernodes"] = len(chk.of("RENDERNODE"))
    rep["textures"] = [(t.s("id"), t.s("texelFormat"), t.u("width"), t.u("height")) for t in chk.of("TEXTURE")]

    # ---- ground_cover.xml
    ne = ET.parse(DR2 / "ground_cover.xml").getroot()
    ne_types = ne.findall("type")
    root = ET.Element("params")
    for i, (num, t) in enumerate(sorted(types.items())):
        base = ne_types[min(num, len(ne_types)) - 1]
        e = ET.SubElement(root, "type", dict(base.attrib, name=f"type {num}"))
        try:
            scale, var = (float(x) for x in t["params"].split(",")[:2])
        except ValueError:
            scale, var = 1.0, 0.3
        lo, hi = max(scale - var, 0.1), scale + var
        for v in t["variants"]:
            ET.SubElement(e, "variant", dict(name=v, scaleMin=f"{lo:.6f}", scaleMax=f"{hi:.6f}", weighting="1.000000",
                                             maxDistance="1.000000", airResistance="1.000000", slope="1.000000"))
    ET.indent(root, "\t")
    xml = '<?xml version="1.0" encoding="UTF-8" ?>\n<!-- usa/pikes_peak (from DR1) -->\n' + \
          ET.tostring(root, encoding="unicode").replace(" />", " />") + "\n"
    (OUT / "ground_cover.xml").write_text(xml, encoding="utf-8", newline="\n")
    (OUT / "report.json").write_text(json.dumps(rep, indent=2))
    print(json.dumps(rep, indent=2))


if __name__ == "__main__":
    main()
