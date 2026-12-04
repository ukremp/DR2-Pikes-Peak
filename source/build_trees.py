"""Pikes trees with stock DR2 models of the right kind, and DR1's far forest as DR2 far trees.

  python build_trees.py PIKES_ARCHIVE      -> work/trees/... (files for build_pikes_variant.py) + report.json

Nothing is converted from DR1; every tree stays at its DR1 spot, rotation, height and track.vis index:
  DR1 firs and pines (pke_fir_large_01_a/b/c/d/f/g, pke_pine_large_01_a/b)
                                                 -> unchanged: New England's firs, as the base build chose them
                                                    (the Scotland firs and Scots pines did not feel right)
  DR1 aspens (pke_decid_tree_01_*, 6 m and up)   -> Scotland's Douglas firs (douglas_fir_03_a/b/c), instead of
                                                    New England's orange autumn birches
  DR1 dead snags (pke_fir_large_01_e/h/i)       -> Greece's lightning-struck trees (gre_lightning_tree_01..05),
                                                   the closest in height
  DR1 bushes (aspens under 6 m)                  -> unchanged (New England bushes)
DR1's far forest is 411 baked 500 m tiles of camera-facing cards (one card = a fir, or a clump of firs). Each card
more than FAR_CLEAR m from the stage's road becomes one New England fir at the card's spot and height, as a stock
"far" tree: flag 1 (outside track.vis; track.vis index after the flag-0 range, as stock).
Tree collision entities (objects.ens) are left alone: invisible cylinders already sized to DR1's tree heights.
"""
import collections, gzip, json, pathlib, re, struct, sys, zlib
from itertools import pairwise
import numpy as np
HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import paths, objmerge, ego_formats   # noqa: E402
from build_roadside import Arch, GAME, POC, DR1, PK, SLOTS   # noqa: E402

OUT = POC / "work" / "trees"
SOURCES = {"sc": "uk__scotland_rally_03", "gr": "greece__greece_rally_02", "ne": "usa__usa_rally_01"}
POOLS = {
    "aspen": ("sc", ["douglas_fir_03_a", "douglas_fir_03_b", "douglas_fir_03_c"]),
    "dead": ("gr", ["gre_lightning_tree_01", "gre_lightning_tree_02", "gre_lightning_tree_03", "gre_lightning_tree_04",
                    "gre_lightning_tree_05"]),
    # New England's firs (already in the Pikes files, as the base build's conifer pool)
    "far": ("ne", ["douglas_fir_01_a", "douglas_fir_01_b", "douglas_fir_02_a", "douglas_fir_02_b", "douglas_fir_02_c"]),
}
ASPEN_MIN_H = 6.0         # DR1 aspens below this were drawn as bushes by the base build; they stay bushes
FAR_CLEAR = 8.0           # m: DR1 cards this close to the road centre are dropped (DR1 draws its cards at the
                          # verge too: much of its roadside forest is cards, objects17 dropped everything < 60 m)
TREE_CLEAR = 8.0          # m: no spawned far tree closer than this to the road centre
TILE_CLEAR = 60.0         # m: no sprite cards this close to the road (real trees stand there instead)
CLUMP4_RANGE = 100.0      # m: a DR1 clump card this close to the road becomes 4 firs,
CLUMP3_RANGE = 300.0      #    this close 3, further out 2 (a DR1 clump card paints 6-8 firs)
TWIN_RANGE = 45.0         # m: far trees this close to the road get collision (as the base build's near trees)
PROBE_SLOT = None         # objects18 drew a sprite tile at the Sector 1 start (slot 2) as a diagnostic
USE_TILES = False         # DR1's far forest beyond the real-tree band is now the heightfield forest map
                          # (build_forestmap.py), as on Scotland's stages; the distance tiles are not built
FAR_ID0 = 350_000         # far-tree unique ids: above DR1's instance tags (largest ~341k) and below 2^19. The
                          # reader packs id << 12 into a signed handle (FUN_140a783d0) and skips trees whose handle
                          # is negative, so ids >= 524,288 are never drawn (objects14's far trees started at 1,000,000).
MAX_TREE_ID = (1 << 19) - 1
# Far (flag-1) trees are batched per zone: FUN_140a9d390 gives each 300 m cell of a 64 x 64 grid (origin = header
# bbox min x, z at +16/+24) its own zone from a byte counter, so a 256th cell gets zone -1 and FUN_140a804d0 writes
# outside its 255-zone table (objects13 crashed at exe+0xa8078b with 1,011 cells). Stock uses 70-146 cells.
FAR_CELL = 300.0
MAX_FAR_CELLS = 200
# Distance tiles (sprites beyond the far-tree band), built like New England's own usa_dist_tree_500_* tiles: one
# model per DR1 tile and DR1 route, of camera-facing cards (4 vertices at the card centre, corners spread by the
# second texture coordinate) with New England's distance-tree atlas, fir cards only. A DR1 card keeps its spot and
# height; its width follows the New England card's proportions.
DIST_PROTO = "usa_dist_tree_500_6500_-5500"       # New England tile cloned for structure, shader and atlas
DIST_COLOUR = 4281808695                           # trees.bin colour of New England's tile records
DIST_ATTR = ('<tree_attributes name="{}" lod_distance_00="3000.00000" lod_distance_01="3000.00000" '
             'fade_out_distance="10.00000" fx_id="0" exclude_ao="false" />')     # New England's tile distance
FIR_CARDS_WIDE = [((0.002, 0.017, 0.173, 0.492), 0.689, 7), ((0.174, 0.042, 0.324, 0.497), 0.632, 3)]  # clumps
FIR_CARDS_NARROW = [((0.174, 0.042, 0.237, 0.497), 0.267, 1), ((0.239, 0.043, 0.323, 0.498), 0.356, 1)]
CARD_GREYS = [0x45, 0x46, 0x4a, 0x4c, 0x4e]        # New England's card tints (ARGB ff-g-g-g)
REC = struct.Struct("<II9f3fIfIIIIIffI")          # DR2 trees.bin record, 96 bytes
DR1_TREE = struct.Struct("<II9f3fIfIIII")         # DR1, 80 bytes


def pool_of(dr1_name, height):
    if re.fullmatch(r"pke_fir_large_01_[ehi]", dr1_name):
        return "dead"
    if dr1_name.startswith("pke_decid_tree_") and height >= ASPEN_MIN_H:
        return "aspen"
    return None


def tile_name(dr1_route, dr1_tile):
    return f"pikes_dist_tree_r{dr1_route}_" + dr1_tile.split("pke_tree_dist_01_a_")[-1]


_tile_ids = {}


def tile_id(nm, pik_ids):
    if nm not in _tile_ids:
        rid = zlib.crc32(nm.encode()) & 0x7FFFFFFF
        assert rid not in pik_ids.values() and rid not in _tile_ids.values(), nm
        _tile_ids[nm] = rid
    return _tile_ids[nm]


def card_vertices(cards):
    """cards (N, 5): centre x y z, DR1 half w, half h -> (vertex bytes, index bytes, bounds lo, hi)."""
    vb, ib = bytearray(), bytearray()
    lo, hi = np.full(3, 1e9), np.full(3, -1e9)
    for q, (x, y, z, hw1, hh) in enumerate(cards):
        h = mix(x, y, z, 3)
        pool = FIR_CARDS_WIDE if hw1 / hh >= 0.6 else FIR_CARDS_NARROW
        weights = [w for *_, w in pool]
        pick = h % sum(weights)
        (u0, v0, u1, v1), aspect, _ = next(c for c, acc in zip(pool, np.cumsum(weights)) if pick < acc)
        hw = hh * aspect
        g = CARD_GREYS[(h >> 8) % len(CARD_GREYS)]
        for (u, v, sx, sy) in ((u1, v0, hw, hh), (u0, v0, -hw, hh), (u0, v1, -hw, -hh), (u1, v1, hw, -hh)):
            vb += struct.pack(">3f", x, y, z) + bytes((0xFF, g, g, g)) + np.array([u, v, sx, sy], ">f2").tobytes()
        ib += struct.pack(">6H", 4 * q, 4 * q + 1, 4 * q + 2, 4 * q + 2, 4 * q + 3, 4 * q)
        lo = np.minimum(lo, (x - hw, y - hh, z - hw)); hi = np.maximum(hi, (x + hw, y + hh, z + hw))
    assert 4 * len(cards) <= 65535
    return bytes(vb), bytes(ib), lo, hi


def build_tile_models(d, plan):
    """Adds one New England-style distance tile per plan entry {name: cards}. Returns {name: (lo, hi)}."""
    proto = d.entry[DIST_PROTO + " Root"]
    rsi = next(n for n in proto.walk() if n.t == "RENDERSTREAMINSTANCE")
    seg = d.entry[rsi.s("indices")[1:]]
    rds = next(n for n in seg.walk() if n.t == "RENDERDATASOURCE")
    db_ref = next(n for n in rds.walk() if n.t == "RENDERSTREAM").s("dataBlock")[1:]
    blk = d.entry[db_ref]
    libs = [d.library(d.lib_type[id(e)]) for e in (proto, seg, blk)]
    bounds = {}
    for n_, (nm, cards) in enumerate(sorted(plan.items())):
        R, S, B = objmerge.clone(proto), objmerge.clone(seg), objmerge.clone(blk)
        ren = {}
        for part in (R, S, B):
            for n in part.walk():
                i = n.s("id")
                if i is not None:
                    ren[i] = f"{nm} Root" if n is R else f"{i}~{nm}"
                    n.set("id", objmerge.rs(ren[i]))
        for part in (R, S, B):
            for n in part.walk():
                for j, (an, av) in enumerate(n.attrs):
                    sv = objmerge.sval(av)
                    if sv and sv.startswith("#") and sv[1:] in ren:
                        n.attrs[j] = (an, objmerge.rs("#" + ren[sv[1:]]))
        vb, ib, lo, hi = card_vertices(cards)
        nv = 4 * len(cards)
        db = next(n for n in B.walk() if n.t == "DATABLOCK")
        db.set("size", objmerge.ptree.ru(len(vb))); db.set("elementCount", objmerge.ptree.ru(nv))
        next(n for n in B.walk() if n.t == "DATABLOCKDATA").data = vb
        ris = next(n for n in S.walk() if n.t == "RENDERINDEXSOURCE")
        ris.set("count", objmerge.ptree.ru(6 * len(cards))); ris.set("maximumIndex", objmerge.ptree.ru(nv - 1))
        next(n for n in S.walk() if n.t == "INDEXSOURCEDATA").data = ib
        bb = struct.pack(">6f", *lo, *hi)
        for n in R.walk():
            if n.t == "BOUNDINGBOX" and n.data is not None and any(struct.unpack(">6f", bytes(n.data))):
                n.data = bb
        for lib, part in zip(libs, (R, S, B)):
            lib.kids.append(part)
        bounds[nm] = (lo, hi)
    d.reindex()
    return bounds


def mix(*v):
    h = 2166136261
    for x in v:
        h = ((h ^ (int(round(x * 10)) & 0xFFFFFFFF)) * 16777619) & 0xFFFFFFFF
    return h


def rd(p):
    b = p.read_bytes()
    return gzip.decompress(b) if b[:2] == b"\x1f\x8b" else b


def dr1_trees(b):
    ntypes, ninst, _, types_at, _, inst_at, _ = struct.unpack_from("<7I", b, 36)
    types = []
    for i in range(ntypes):
        p, idx, *bb, _z, _c = struct.unpack_from("<II6fII", b, 64 + 40 * i)
        types.append((b[p:b.index(b"\0", p)].decode(), bb))
    return types, [DR1_TREE.unpack_from(b, inst_at + 80 * k) for k in range(ninst)]


def tile_cards(d, root):
    """DR1 distant tile: card centres (tile-local) and half sizes (w, h). All four corners of a card share the
    centre; the shader spreads them by the second texture coordinate."""
    rsi = next(n for n in root.walk() if n.t == "RENDERSTREAMINSTANCE")
    rds = next(n for n in d.entry[rsi.s("indices")[1:]].walk() if n.t == "RENDERDATASOURCE")
    db_id = next(n for n in rds.walk() if n.t == "RENDERSTREAM").s("dataBlock")[1:]
    db = next(n for n in d.entry[db_id].walk() if n.t == "DATABLOCK" and n.s("id") == db_id)
    raw = bytes(next(n for n in db.walk() if n.t == "DATABLOCKDATA").data)
    a = np.frombuffer(raw, np.uint8).reshape(-1, 24)
    pos = a[:, :12].copy().view(">f4").reshape(-1, 3).astype(float)
    assert np.allclose(pos[0::4], pos[1::4]) and np.allclose(pos[0::4], pos[3::4])
    half = np.abs(a[:, 20:24].copy().view(">f2").reshape(-1, 2).astype(float))[0::4]
    return pos[0::4], half


def road_points(dr1_route):
    gates = ego_formats.read_xml((DR1 / dr1_route / "progress_track.xml").read_bytes()).find("gates")
    road = np.array([[float(x) for x in g.find("crossing").text.split()] for g in gates])[:, [0, 2]]
    pts = []
    for a, b in pairwise(road):
        n = max(1, int(np.hypot(*(b - a)) // 10))
        pts += [a + (b - a) * k / n for k in range(n)]
    return np.array(pts)


def far_from_road(p, road, clear):
    grid = collections.defaultdict(list)
    cell = max(clear, 50.0)
    for i, (x, z) in enumerate(road):
        grid[(int(x // cell), int(z // cell))].append(i)
    keep = np.ones(len(p), bool)
    for j, (x, z) in enumerate(p):
        gx, gz = int(x // cell), int(z // cell)
        for a in range(gx - 1, gx + 2):
            for b in range(gz - 1, gz + 2):
                idx = grid.get((a, b))
                if idx and (((road[idx, 0] - x) ** 2 + (road[idx, 1] - z) ** 2).min() < clear * clear):
                    keep[j] = False
                    break
            if not keep[j]:
                break
    return keep


def main():
    pik = Arch(sys.argv[1])
    src = {k: Arch(GAME / "locations" / (v + ".nefs")) for k, v in SOURCES.items()}
    base = {k: next(x for x in a.items if x.endswith("/trees_references.xml")).rsplit("/", 1)[0] + "/" for k, a in src.items()}
    rep = {}
    names = {s: sorted({n for p, (ss, ns) in POOLS.items() if ss == s for n in ns}) for s in SOURCES}
    # ---- source reference lines, attributes, and record templates (colour etc. per model)
    ref_line, ref_h, rec_tpl, attr_line = {}, {}, {}, {}
    for s, a in src.items():
        refs = a.read(base[s] + "trees_references.xml").decode("utf-8-sig")
        ids = {}
        for m in re.finditer(r'[ \t]*<instanceref reference_id="(\d+)" filename="([^"]+)"[^>]*bounds_max="([^"]+)"[^>]*/>', refs):
            if m.group(2) in names[s]:
                ref_line[m.group(2)] = m.group(0).strip(); ref_h[m.group(2)] = float(m.group(3).split()[1])
                ids[int(m.group(1))] = m.group(2)
        for r in range(6):
            p = base[s] + f"route_{r}/trees.bin"
            if not a.has(p):
                continue
            t = a.read(p)
            for k in range((len(t) - 72) // 96):
                rec = REC.unpack_from(t, 72 + 96 * k)
                if rec[0] in ids and ids[rec[0]] not in rec_tpl:
                    rec_tpl[ids[rec[0]]] = rec
            at = a.read(base[s] + f"route_{r}/tree_attributes.xml").decode("utf-8", "replace") if a.has(base[s] + f"route_{r}/tree_attributes.xml") else ""
            for n in names[s]:
                m = re.search(r'<tree_attributes name="' + re.escape(n) + r'"[^>]*/>', at)
                if m and n not in attr_line:
                    attr_line[n] = m.group(0)
    for s in SOURCES:
        for n in names[s]:
            assert n in ref_line and n in rec_tpl and n in attr_line, (s, n, n in ref_line, n in rec_tpl, n in attr_line)
    # ---- models into trees.pssg ('<name> Root' must keep its name: trees.bin draws through it)
    dst = objmerge.Pssg(pik.read(PK + "trees.pssg"))
    tex_need = collections.defaultdict(set)
    for s, a in src.items():
        roots = [n + " Root" for n in names[s] if n + " Root" not in dst.entry]
        if not roots:                                   # New England's firs: already in the Pikes files
            rep[f"models_{s}"] = dict(roots=0)
            continue
        sp = objmerge.Pssg(a.read(base[s] + "trees.pssg"))
        ren, _, n_copied = objmerge.merge_models(dst, sp, roots, "foreign", s)
        assert not any(k.endswith(" Root") for k in ren), ren
        for r in roots:
            todo, seen = [dst.entry[r]], set()
            while todo:
                e = todo.pop()
                if id(e) in seen:
                    continue
                seen.add(id(e))
                for n_ in e.walk():
                    for k, v in n_.attrs:
                        sv = objmerge.sval(v)
                        if sv and sv.startswith("treestextures.pssg#"):
                            tex_need[s].add(sv.split("#", 1)[1])
                        elif sv and sv.startswith("#") and sv[1:] in dst.entry:
                            todo.append(dst.entry[sv[1:]])
        rep[f"models_{s}"] = dict(roots=len(roots), entries_copied=n_copied, renamed=len(ren))
        del sp
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "trees.pssg").write_bytes(dst.serialize())
    del dst
    dt = objmerge.Pssg(pik.read(PK + "treestextures.pssg"))
    for s, a in src.items():
        if not tex_need[s]:
            continue
        st = objmerge.Pssg(a.read(base[s] + "treestextures.pssg"))
        rep[f"textures_{s}"] = dict(needed=len(tex_need[s]), added=len(objmerge.merge_textures(dt, st, tex_need[s])))
        del st
    (OUT / "treestextures.pssg").write_bytes(dt.serialize())
    del dt
    # ---- Pikes references: new models get ids from their source (checked unique)
    raw_refs = pik.read(PK + "trees_references.xml")
    bom = raw_refs.startswith(b"\xef\xbb\xbf")
    refs = raw_refs.decode("utf-8-sig")
    pik_ids = {m.group(2): int(m.group(1)) for m in re.finditer(r'reference_id="(\d+)" filename="([^"]+)"', refs)}
    for n, line in ref_line.items():
        if n not in pik_ids:
            rid = int(re.search(r'reference_id="(\d+)"', line).group(1))
            assert rid not in pik_ids.values(), (n, rid)
            end = refs.rindex("</instancelist>")
            refs = refs[:end].rstrip(" \t") + "    " + line + "\r\n  " + refs[end:]
            pik_ids[n] = rid
    ref_bounds_h = {m.group(2): float(m.group(3).split()[1]) for m in
                    re.finditer(r'reference_id="(\d+)" filename="([^"]+)"[^>]*bounds_max="([^"]+)"', refs)}
    # ---- DR1 far forest: card spots per DR1 route
    d1 = objmerge.Pssg(rd(DR1 / "trees.pssg"))
    tile_cache, tile_plan, tile_ref = {}, {}, {}
    per_route_count = collections.defaultdict(collections.Counter)
    rep["routes"] = {}
    for slot, r in SLOTS.items():
        rt = f"route_{r}"
        types, inst = dr1_trees((DR1 / rt / "trees.bin").read_bytes())
        t = pik.read(PK + f"route_{slot}/trees.bin")
        head = bytearray(t[:72])
        recs = [list(REC.unpack_from(t, 72 + 96 * k)) for k in range((len(t) - 72) // 96)]
        assert all(rec[16] == 0 for rec in recs)
        n0 = len(recs)
        swapped = collections.Counter()
        for rec in recs:
            k = rec[1]
            name, bb = types[inst[k][0]]
            m = list(inst[k][2:11])
            sy = (m[3] ** 2 + m[4] ** 2 + m[5] ** 2) ** 0.5
            height = sy * bb[4]                       # as the base build measured it
            pool = pool_of(name, height)
            if not pool:
                continue
            cands = POOLS[pool][1]
            h = mix(k, *inst[k][11:14])
            if pool == "dead":            # closest heights first, a little variety among the two best
                cands = sorted(cands, key=lambda n: abs(np.log(height / ref_bounds_h[n])))[:2]
            target = cands[h % len(cands)]
            f = min(max(height / ref_bounds_h[target], 0.3), 2.0) / sy
            tpl = rec_tpl[target]
            rec[0] = pik_ids[target]
            rec[2:11] = [x * f for x in m]
            rec[14:16] = list(tpl[14:16]); rec[21:24] = list(tpl[21:24])
            swapped[target] += 1
        # far trees from DR1's tiles; columns: world x y z, half w h, tile record index k, tile-local x y z
        road = road_points(rt)
        far = []
        for k, ir in enumerate(inst):
            name = types[ir[0]][0]
            if "dist" not in name:
                continue
            M = np.array(ir[2:11]).reshape(3, 3)
            assert np.allclose(M, np.eye(3), atol=1e-4), name
            if name not in tile_cache:
                tile_cache[name] = tile_cards(d1, d1.entry[name + " Root"])
            pos, half = tile_cache[name]
            far.append(np.hstack([pos + np.array(ir[11:14]), half, np.full((len(pos), 1), k), pos]))
        F = np.vstack(far) if far else np.zeros((0, 9))
        F = F[F[:, 4] >= 2.0]                                         # not the tiny ground cards
        F = F[far_from_road(F[:, [0, 2]], road, FAR_CLEAR)]
        F_all = F
        # header bbox first (it is the zone grid's origin), from every tree that could be written
        lo = struct.unpack_from("<3f", head, 16); hi = struct.unpack_from("<3f", head, 32)
        xs = [rec[11] for rec in recs] + list(F[:, 0]); zs = [rec[13] for rec in recs] + list(F[:, 2])
        ys = [rec[12] for rec in recs] + list(F[:, 1] - F[:, 4])
        lo = (min(lo[0], min(xs) - 50), min(lo[1], min(ys) - 50), min(lo[2], min(zs) - 50))
        hi = (max(hi[0], max(xs) + 50), max(hi[1], max(ys) + 50), max(hi[2], max(zs) + 50))
        assert hi[0] - lo[0] < 64 * FAR_CELL and hi[2] - lo[2] < 64 * FAR_CELL
        struct.pack_into("<3f", head, 16, *lo); struct.pack_into("<3f", head, 32, *hi)
        # far trees only in the MAX_FAR_CELLS cells nearest the stage's road
        cell = (((F[:, 0] - lo[0]) // FAR_CELL).astype(int) + ((F[:, 2] - lo[2]) // FAR_CELL).astype(int) * 64)
        ucells = np.unique(cell)
        cx = (ucells % 64 + 0.5) * FAR_CELL + lo[0]; cz = (ucells // 64 + 0.5) * FAR_CELL + lo[2]
        dist = np.array([np.sqrt(((road[::4] - (x, z)) ** 2).sum(1)).min() for x, z in zip(cx, cz)])
        keep_cells = set(ucells[np.argsort(dist)[:MAX_FAR_CELLS]].tolist())
        in_band = np.array([c in keep_cells for c in cell], bool) if len(F) else np.zeros(0, bool)
        F = F_all[in_band]
        far_reach = float(np.sort(dist)[min(MAX_FAR_CELLS, len(dist)) - 1]) if len(dist) else 0.0
        # beyond the band: DR1's cards become cards of New England's own distance-tree tiles (sprites), one tile model
        # per DR1 tile and DR1 route, drawn through DR1's tile slot (track.vis index kept)
        T = F_all[~in_band]
        T = T[far_from_road(T[:, [0, 2]], road, TILE_CLEAR)] if len(T) else T     # no sprites at the verge
        tiles = tile_plan.setdefault(r, {})
        for k in np.unique(T[:, 5]).astype(int) if (len(T) and USE_TILES) else []:
            nm = tile_name(r, types[inst[k][0]][0])
            tiles.setdefault(nm, T[T[:, 5] == k][:, [6, 7, 8, 3, 4]])
            tile_ref.setdefault(nm, None)
        n_tiles = 0
        for rec in recs:
            k = rec[1]
            nm = tile_name(r, types[inst[k][0]][0]) if "dist" in types[inst[k][0]][0] else None
            if nm and nm in tiles:
                rec[0] = tile_id(nm, pik_ids)
                rec[2:11] = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]
                rec[11:14] = list(inst[k][11:14])
                rec[14:16] = [DIST_COLOUR, 1.0]; rec[21:24] = [0.0, 0.0, 0]
                n_tiles += 1
        # probe (one stage only): the DR1 roadside tree nearest the start line draws a whole sprite tile centred
        # on the start, to show in game whether tile models render at all (DR1's track.vis may hide tile slots)
        if PROBE_SLOT is not None and slot == PROBE_SLOT and tiles:
            pnm = max(tiles, key=lambda n_: len(tiles[n_]))
            start = road[0]
            near_k = [i for i, rec in enumerate(recs) if "dist" not in types[inst[rec[1]][0]][0]]
            pi = min(near_k, key=lambda i: (recs[i][11] - start[0]) ** 2 + (recs[i][13] - start[1]) ** 2)
            cards = tiles[pnm]
            gy = recs[pi][12]
            recs[pi][0] = tile_id(pnm, pik_ids)
            recs[pi][2:11] = [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0]
            recs[pi][11:14] = [start[0] - cards[:, 0].mean(), gy - np.median(cards[:, 1] - cards[:, 4]), start[1] - cards[:, 2].mean()]
            recs[pi][14:16] = [DIST_COLOUR, 1.0]; recs[pi][21:24] = [0.0, 0.0, 0]
            rep["probe"] = dict(slot=slot, tile=pnm, replaced_tree_index=recs[pi][1], at=[round(v, 1) for v in recs[pi][11:14]])
        # real far trees: a DR1 clump card becomes 2 New England firs (3 within CLUMP3_RANGE of the road), a
        # single-tree card 1, spread across the card's width; none closer than TREE_CLEAR to the road centre
        near3 = ~far_from_road(F[:, [0, 2]], road, CLUMP3_RANGE) if len(F) else np.zeros(0, bool)
        near4 = ~far_from_road(F[:, [0, 2]], road, CLUMP4_RANGE) if len(F) else np.zeros(0, bool)
        spawn = []
        for (x, y, z, hw, hh, *_), c3, c4 in zip(F, near3, near4):
            hsh = mix(x, z, 7)
            n_ = 1 if hw / hh < 0.6 else (4 if c4 else 3 if c3 else 2)
            a_ = ((hsh >> 4) % 6283) / 1000.0
            dx, dz = np.cos(a_), np.sin(a_)
            for i_ in range(n_):
                off = 0.0 if n_ == 1 else (i_ / (n_ - 1) - 0.5) * 1.2 * hw
                jit = (((hsh >> (8 + 3 * i_)) % 1000) / 1000 - 0.5) * 0.5 * hw if n_ > 1 else 0.0
                spawn.append((x + dx * off - dz * jit, y, z + dz * off + dx * jit, hh, mix(x, z, i_, 11)))
        P = np.array(spawn) if spawn else np.zeros((0, 5))
        P = P[far_from_road(P[:, [0, 2]], road, TREE_CLEAR)] if len(P) else P
        if len(P):                                    # trees spread across a card stay in the chosen cells
            pc = ((P[:, 0] - lo[0]) // FAR_CELL).astype(int) + ((P[:, 2] - lo[2]) // FAR_CELL).astype(int) * 64
            P = P[np.array([c in keep_cells for c in pc], bool)]
        twin = ~far_from_road(P[:, [0, 2]], road, TWIN_RANGE) if len(P) else np.zeros(0, bool)
        new, twins = [], []
        for j, ((x, y, z, hh, hsh), tw) in enumerate(zip(P, twin)):
            hsh = int(hsh)
            target = POOLS["far"][1][hsh % len(POOLS["far"][1])]
            height = 2 * hh * (0.75 + 0.3 * ((hsh >> 8) % 1000) / 1000)
            s_ = height / ref_bounds_h[target]
            a_ = ((hsh >> 4) % 6283) / 1000.0
            c, s2 = np.cos(a_) * s_, np.sin(a_) * s_
            tpl = rec_tpl[target]
            base_y = y - hh
            mat = [c, 0.0, -s2, 0.0, s_, 0.0, s2, 0.0, c]
            new.append([pik_ids[target], n0 + j] + mat + [x, base_y, z]
                       + list(tpl[14:16]) + [1, 0, FAR_ID0 + j, 0, 1] + list(tpl[21:24]))
            if tw:                                    # collision, as the base build gives near trees
                twins.append(f'\t\t<TEMPLATEBASICENTITYINSTANCE id="{target}_pf{j}" uri="route_objecttypes.pssg#{target}" '
                             f'instance_tag="{FAR_ID0 + j}" layer_mask="0">\r\n\t\t\t<TEMPLATETRANSFORM>'
                             + " ".join(format(v, ".9g") for v in (mat[0:3] + [0] + mat[3:6] + [0] + mat[6:9] + [0] + [x, base_y, z, 1]))
                             + " </TEMPLATETRANSFORM>\r\n\t\t</TEMPLATEBASICENTITYINSTANCE>\r\n")
            swapped["far:" + target] += 1
        ens = pik.read(PK + f"route_{slot}/objects.ens").decode("utf-8")
        end = ens.rindex("</PSSGDATABASE>")
        ens = ens[:end].rstrip("\t ") + "".join(twins) + "\t" + ens[end:]
        allrecs = recs + new
        allrecs.sort(key=lambda rec: (rec[0], rec[1]))
        n_cells = len({int((rec[11] - lo[0]) // FAR_CELL) + int((rec[13] - lo[2]) // FAR_CELL) * 64 for rec in new})
        assert n_cells <= 255, n_cells
        ids = [rec[18] for rec in allrecs]
        assert max(ids) <= MAX_TREE_ID and len(set(ids)) == len(ids), (max(ids), len(ids) - len(set(ids)))
        struct.pack_into("<IIII", head, 48, len(allrecs), 0, len(new), 72)
        struct.pack_into("<II", head, 64, 0, len(allrecs))
        d = OUT / f"route_{slot}"; d.mkdir(parents=True, exist_ok=True)
        (d / "trees.bin").write_bytes(bytes(head) + b"".join(REC.pack(*rec) for rec in allrecs))
        (d / "objects.ens").write_text(ens, encoding="utf-8", newline="")
        for rec in allrecs:
            per_route_count[slot][rec[0]] += 1
        # attributes for the new models
        at = pik.read(PK + f"route_{slot}/tree_attributes.xml").decode("utf-8", "replace")
        lines = [line for n, line in attr_line.items() if f'name="{n}"' not in at]
        lines += [DIST_ATTR.format(nm) for nm in sorted(tiles)]          # DR1's tile draw distance
        end = at.rindex("</tree_attribute_list>")
        at = at[:end].rstrip(" \t\r\n") + "".join("\n\t" + x for x in lines) + "\n" + at[end:]
        (d / "tree_attributes.xml").write_text(at, encoding="utf-8", newline="")
        rep["routes"][f"route_{slot}"] = dict(dr1_route=rt, near=n0, far=len(new), far_cells=n_cells,
                                              far_cells_reach_m=round(far_reach), distance_tiles=n_tiles,
                                              distance_cards=int(len(T)), far_collision=len(twins), swapped=dict(swapped))
    # ---- distance tile models (trees.pssg) and their references
    plan = {nm: cards for r_, tiles in tile_plan.items() for nm, cards in tiles.items()}
    tile_bounds = {}
    if plan:
        dst = objmerge.Pssg((OUT / "trees.pssg").read_bytes())
        tile_bounds = build_tile_models(dst, plan)
        (OUT / "trees.pssg").write_bytes(dst.serialize())
        del dst
    for nm, (lo_, hi_) in sorted(tile_bounds.items()):
        rid = tile_id(nm, pik_ids)
        line = (f'<instanceref reference_id="{rid}" filename="{nm}" prebaked_shadows="0" '
                f'bounds_min="{lo_[0]:.6f} {lo_[1]:.6f} {lo_[2]:.6f} " bounds_max="{hi_[0]:.6f} {hi_[1]:.6f} {hi_[2]:.6f} " '
                f'max_instances="1" />')
        end = refs.rindex("</instancelist>")
        refs = refs[:end].rstrip(" \t") + "    " + line + "\r\n  " + refs[end:]
    rep["distance_tiles"] = dict(models=len(plan), cards=int(sum(len(c) for c in plan.values())))
    # ---- pools: total over the six stage slots (stock: max_instances = sum over its routes)
    need = collections.Counter()
    for slot, c in per_route_count.items():
        need.update(c)

    def bump(m):
        rid, cur = int(m.group(1)), int(m.group(3))
        want = need.get(rid, 0)
        return m.group(0) if want <= cur else m.group(0)[:m.start(3) - m.start(0)] + str(want) + '"'
    refs = re.sub(r'reference_id="(\d+)"([^>]*?)max_instances="(\d+)"', bump, refs)
    n_refs = len(re.findall(r"<instanceref ", refs))
    refs = re.sub(r'reference_num="\d+"', f'reference_num="{n_refs}"', refs, count=1)
    refs = objmerge.sort_references(refs)
    (OUT / "trees_references.xml").write_text(("﻿" if bom else "") + refs, encoding="utf-8", newline="")
    rep["pools"] = {n: need[pik_ids[n]] for n in sorted({n for _, ns in POOLS.values() for n in ns})}
    (OUT / "report.json").write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep, indent=1))


if __name__ == "__main__":
    main()
