"""Pikes distant forest the way DR2 paints it on its most forested stages (Scotland 03/04, Wales 02): a forest map
in landscape.heightfield, drawn with a sheet of distant-tree sprites.

  python build_forestmap.py PIKES_ARCHIVE   -> work/forest/landscape.heightfield, work/forest/distance_trees.pssg,
                                               work/forest/report.json, work/forest/forestmap.png

landscape.heightfield (loader exe 0x1406b1fd0): 'LAND' u32 1, u32 12, then chunks (tag, u32 12, u32 size, payload):
  HMAP  heights (Pikes' own, kept byte for byte)
  TTYP  sprite types: 64 x (width, height, u0, v0, u1, v1) in 8 groups of 8, a 0x360 block, names, and the sheet's
        texture id. Copied unchanged from Scotland 03: group 1 = dense fir stands (8-12 firs, 25 m), no autumn trees.
  TREE  u32 1, 1, 1024, 1024, then a byte pair per cell: group (255 none), density (0 none). Same extent and centre as
        HMAP, x-major: index = xcell * 1024 + (1023 - zcell). Checked on Scotland 03: with this layout all 59,609 of
        its real trees fall inside the map's empty corridor (5.9% of the map).
The sheet is Scotland's distance_trees.pssg (the exe loads that file name), copied unchanged.

Nothing is converted from DR1: DR1's forest only decides where the map paints and how densely. Density per cell =
DR1's tile cards (a clump card counts 7 firs, a single card 1) plus DR1's roadside trees, smoothed over neighbouring
cells. As on stock stages the map leaves a corridor along every Pikes road (CORRIDOR m), where real trees stand.
"""
import collections, json, pathlib, struct, sys
import numpy as np
HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import objmerge   # noqa: E402
import build_trees as bt   # noqa: E402
from build_roadside import Arch, GAME, POC, DR1, PK   # noqa: E402

OUT = POC / "work" / "forest"
SOURCE = "uk__scotland_rally_03"
GROUP = 1                 # Scotland TTYP group 1: fir stands (types 8, 9 wide clumps; 10 a single fir)
CORRIDOR = 80.0           # m: no painted forest this close to any Pikes road (stock: from 63-98 m, mostly 170 m+)
FULL = 160                # density byte of full forest (Scotland's forest cells: most 150-170)
MAX_DENSITY = 220
MIN_TREES_PER_KM2 = 1500  # thinner DR1 cover than this stays bare
CLUMP_TREES, SINGLE_TREES = 7.0, 1.0
N = 1024


def chunks(h):
    assert h[:4] == b"LAND"
    o, out = 12, {}
    while o + 12 <= len(h):
        tag = h[o:o + 4].decode("latin-1")
        hdr, size = struct.unpack_from("<II", h, o + 4)
        assert hdr == 12
        out[tag] = h[o + 12:o + 12 + size]
        o += 12 + size
    assert o == len(h), (o, len(h))
    return out


def chunk(tag, payload):
    return tag.encode() + struct.pack("<II", 12, len(payload)) + payload


def blur(a, r):
    """box blur, radius r cells, twice (close to a Gaussian)."""
    for _ in range(2):
        for ax in (0, 1):
            c = np.cumsum(np.pad(a, [(r + 1, r) if i == ax else (0, 0) for i in range(2)]), axis=ax)
            a = (np.take(c, range(2 * r + 1, c.shape[ax]), axis=ax) - np.take(c, range(0, c.shape[ax] - 2 * r - 1), axis=ax)) / (2 * r + 1)
    return a


def main():
    pik = Arch(sys.argv[1])
    src = Arch(GAME / "locations" / (SOURCE + ".nefs"))
    sbase = next(x for x in src.items if x.endswith("/landscape.heightfield")).rsplit("/", 1)[0] + "/"
    sch = chunks(src.read(sbase + "landscape.heightfield"))
    ttyp = sch["TTYP"]
    tree_head = sch["TREE"][:16]
    assert struct.unpack_from("<4I", tree_head) == (1, 1, N, N)
    types = [struct.unpack_from("<6f", ttyp, 24 * i) for i in range(64)]
    group_types = [(i, round(t[0], 1), round(t[1], 1)) for i, t in enumerate(types) if 8 * GROUP <= i < 8 * GROUP + 8 and t[0] > 0]
    assert group_types, "no sprite types in that group"
    # ---- Pikes heights (kept) and the map frame
    hf = pik.read(PK + "landscape.heightfield")
    pch = chunks(hf)
    hm = pch["HMAP"]
    ver, W, H, ex, ez = struct.unpack_from("<5I", hm, 0)
    ox, oy, oz = struct.unpack_from("<3f", hm, 20)
    cx, cz = -ox, -oz
    x0, z0 = cx - ex / 2, cz - ez / 2
    cell_x, cell_z = ex / N, ez / N
    # ---- DR1 forest: tile cards (world) and roadside trees, all DR1 routes
    d1 = objmerge.Pssg(bt.rd(DR1 / "trees.pssg"))
    dens = np.zeros((N, N))                                   # [xcell, zcell], trees per cell
    tiles_done, near_seen = set(), set()
    roads = []
    for rt in ("route_0", "route_2", "route_4", "route_6"):
        types1, inst = bt.dr1_trees((DR1 / rt / "trees.bin").read_bytes())
        roads.append(bt.road_points(rt))
        for ir in inst:
            name = types1[ir[0]][0]
            if "dist" in name:
                if name in tiles_done:
                    continue
                tiles_done.add(name)
                pos, half = bt.tile_cards(d1, d1.entry[name + " Root"])
                p = pos + np.array(ir[11:14])
                w = np.where(half[:, 0] / np.maximum(half[:, 1], 1e-3) >= 0.6, CLUMP_TREES, SINGLE_TREES)
                w[half[:, 1] < 2.0] = 0.0                     # tiny ground cards
            else:
                key = tuple(np.round(ir[11:14], 1))
                if key in near_seen:
                    continue
                near_seen.add(key)
                p, w = np.array([ir[11:14]]), np.array([1.0])
            xi = np.floor((p[:, 0] - x0) / cell_x).astype(int); zi = np.floor((p[:, 2] - z0) / cell_z).astype(int)
            ok = (xi >= 0) & (xi < N) & (zi >= 0) & (zi < N)
            np.add.at(dens, (xi[ok], zi[ok]), w[ok])
    per_km2 = blur(dens, 2) / (cell_x * cell_z / 1e6)
    # ---- corridor along every road
    road = np.vstack(roads)
    rx = np.floor((road[:, 0] - x0) / cell_x).astype(int); rz = np.floor((road[:, 1] - z0) / cell_z).astype(int)
    near_road = np.zeros((N, N), bool)
    r = int(np.ceil(CORRIDOR / min(cell_x, cell_z))) + 1
    xs = (np.arange(N) + 0.5) * cell_x + x0; zs = (np.arange(N) + 0.5) * cell_z + z0
    for a, b, wx, wz in zip(rx, rz, road[:, 0], road[:, 1]):
        a0, a1, b0, b1 = max(a - r, 0), min(a + r + 1, N), max(b - r, 0), min(b + r + 1, N)
        if a0 >= a1 or b0 >= b1:
            continue
        dx = xs[a0:a1, None] - wx; dz = zs[None, b0:b1] - wz
        near_road[a0:a1, b0:b1] |= dx * dx + dz * dz < CORRIDOR * CORRIDOR
    # ---- density byte: DR1's median forest density -> FULL
    forest = (per_km2 >= MIN_TREES_PER_KM2) & ~near_road
    med = float(np.median(per_km2[forest])) if forest.any() else 1.0
    byte1 = np.where(forest, np.clip(np.round(per_km2 / med * FULL), 1, MAX_DENSITY), 0).astype(np.uint8)
    byte0 = np.where(byte1 > 0, GROUP, 255).astype(np.uint8)
    grid = np.zeros((N, N, 2), np.uint8)                      # [xcell, 1023 - zcell]
    grid[:, :, 0] = byte0[:, ::-1]
    grid[:, :, 1] = byte1[:, ::-1]
    tree = tree_head + grid.tobytes()
    out = b"LAND" + struct.pack("<II", 1, 12) + chunk("HMAP", hm) + chunk("TTYP", ttyp) + chunk("TREE", tree)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "landscape.heightfield").write_bytes(out)
    (OUT / "distance_trees.pssg").write_bytes(src.read(sbase + "distance_trees.pssg"))
    # ---- picture: forest density (green), corridor (red), roads (white)
    from PIL import Image
    img = np.zeros((N, N, 3), np.uint8)
    img[:, :, 1] = byte1
    img[:, :, 0] = np.where(near_road & (per_km2 >= MIN_TREES_PER_KM2), 160, 0)
    img[rx.clip(0, N - 1), rz.clip(0, N - 1)] = (255, 255, 255)
    Image.fromarray(np.transpose(img, (1, 0, 2))[::-1]).save(OUT / "forestmap.png")   # north up, east right
    rep = dict(sheet_source=SOURCE, group=GROUP, group_types=group_types, cell_m=[round(cell_x, 2), round(cell_z, 2)],
               dr1_tiles=len(tiles_done), dr1_roadside_trees=len(near_seen),
               dr1_median_forest_trees_per_km2=round(med), painted_cells=int((byte1 > 0).sum()),
               painted_share=round(float((byte1 > 0).mean()), 3), corridor_cells=int(near_road.sum()),
               density_byte=dict(collections.Counter((byte1[byte1 > 0] // 20 * 20).tolist()).most_common(8)),
               heightfield_bytes=len(out))
    (OUT / "report.json").write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep, indent=1))


if __name__ == "__main__":
    main()
