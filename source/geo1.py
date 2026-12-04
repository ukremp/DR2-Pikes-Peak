"""Summarise terrain pssgs from both games. Caches decompressed files under scratch/cache."""
import collections, json, pathlib, struct, sys, zlib
sys.path.insert(0, str(pathlib.Path(__file__).parent))
import nefslib
from pssglib import Pssg

HERE = pathlib.Path(__file__).parent
import paths
CACHE = paths.ROOT / "cache"
CACHE.mkdir(exist_ok=True)
DR1 = paths.DR1 / "tracks/locations/usa/pikes_peak"
A = nefslib.open_archive(nefslib.DR2 / "locations/usa__usa_rally_01.nefs")
INV = {i["path"]: i for i in A.inventory()}


def load(game, rel):
    c = CACHE / f"{game}_{rel.replace('/', '_')}"
    if c.exists():
        return c.read_bytes()
    if game == "dr1":
        d = (DR1 / rel).read_bytes()
        if d[:2] == b"\x1f\x8b":
            d = zlib.decompress(d, 31)
    else:
        d = nefslib.extract(A, INV["tracks/locations/usa/usa_rally_01/" + rel])
        if d[:2] == b"\x1f\x8b":
            d = zlib.decompress(d, 31)
    c.write_bytes(d)
    return d


def summarise(game, rel, out):
    b = load(game, rel)
    p = Pssg(b)
    w = out.write
    w(f"\n===== {game} {rel}  {len(b)/1e6:.0f} MB  nodes={len(p.nodes)}\n")
    c = collections.Counter()
    sz = collections.Counter()
    for n in p.nodes:
        c[n["t"]] += 1
        if not n["kids"]:
            sz[n["t"]] += n["end"] - n["off"]
    w(" counts: " + ", ".join(f"{k}={v}" for k, v in c.most_common(45)) + "\n")
    w(" payload MB: " + ", ".join(f"{k}={v/1e6:.0f}" for k, v in sz.most_common(10)) + "\n")

    # streams per datablock signature
    sig = collections.Counter()
    verts = 0
    for db in p.of_type("DATABLOCK"):
        parts = []
        for k in db["kids"]:
            n = p.nodes[k]
            if n["t"] == "DATABLOCKSTREAM":
                a = n["a"]
                parts.append(f"{a.get('renderType')}:{a.get('dataType')}@{a.get('offset')}/{a.get('stride')}")
        sig[" ".join(parts)] += 1
        verts += db["a"].get("elementCount", 0) if isinstance(db["a"].get("elementCount"), int) else 0
    w(f" datablock layouts ({len(sig)}), total elements {verts}:\n")
    for s, n in sig.most_common(14):
        w(f"   {n:6d} x {s}\n")

    # shader instances
    si = collections.Counter()
    params = collections.defaultdict(lambda: collections.Counter())
    for n in p.of_type("SHADERINSTANCE"):
        g = str(n["a"].get("shaderGroup", "?")).lstrip("#").split(".")[-2:] if False else str(n["a"].get("shaderGroup", "?"))
        si[g] += 1
        for k in n["kids"]:
            ch = p.nodes[k]
            if ch["t"] == "SHADERINPUT":
                a = ch["a"]
                params[g][f"{a.get('parameterID')}:{a.get('type')}:{str(a.get('texture', ''))[:0]}"] += 1
    w(f" shader groups ({len(si)}):\n")
    for s, n in si.most_common(30):
        w(f"   {n:5d}  {s}\n")
    out_params = {g: dict(v) for g, v in params.items()}
    (HERE / f"params_{game}_{rel.replace('/', '_')}.json").write_text(json.dumps(out_params, indent=0))

    # textures
    tx = collections.Counter()
    for n in p.of_type("TEXTURE"):
        a = n["a"]
        tx[(a.get("texelFormat"), a.get("width"), a.get("height"))] += 1
    w(f" textures {sum(tx.values())}: {tx.most_common(10)}\n")
    # render index
    ix = collections.Counter()
    for n in p.of_type("RENDERINDEXSOURCE"):
        ix[(n["a"].get("primitive"), n["a"].get("format"))] += 1
    w(f" index sources: {ix.most_common(5)}\n")
    # hierarchy outline
    def outline(i, d, lim):
        n = p.nodes[i]
        kids = collections.Counter(p.nodes[k]["t"] for k in n["kids"])
        a = {k: v for k, v in list(n["a"].items())[:5]}
        w("   " + "  " * d + f"{n['t']} {a} kids={dict(kids.most_common(6))}\n")
        if d < lim:
            seen = set()
            for k in n["kids"]:
                t = p.nodes[k]["t"]
                if t in seen:
                    continue
                seen.add(t)
                outline(k, d + 1, lim)
    outline(p.root, 0, 7)
    return p


if __name__ == "__main__":
    with open(HERE / "geo1.txt", "w", encoding="utf8") as out:
        for game, rel in (("dr1", "route_0/routesplit.pssg"), ("dr1", "tracksplit.pssg"), ("dr2", "tracksplit.pssg"),
                          ("dr1", "route_0/terrain_lm_day.pssg"), ("dr1", "patchup_ot.pssg"), ("dr2", "patchup_ot.pssg")):
            summarise(game, rel, out)
            out.flush()
