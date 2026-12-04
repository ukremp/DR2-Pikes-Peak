r"""Real-tree density by distance from the road (trees per km2 in each band, both sides), to compare the Pikes build
with DR1 Pikes and with stock DR2 stages. Painted distant forest (heightfield TREE map) is not counted.

  python tree_density.py [SLOT] [STOCK_LOCATION ...]
    SLOT: Pikes stage slot 0-5 (default 2 = Sector 1, DR1 route_2)
    e.g.  python tree_density.py 2 uk__scotland_rally_03 usa__usa_rally_01

DR1 counts its roadside trees plus its far-forest cards, a clump card as 7 firs (what its sprite shows), a single
card as 1. Results from 2026-11-21 (Sector 1, per km2):
  band (m)         0-15  15-30 30-60 60-100 100-200 200-400 400-800 0.8-1.5k 1.5-3k
  DR1              12k   32k   19k   20k    19k     16k     14k     14k      12k
  objects18        12k   32k   14k   9k     7k      5k      4k      2.6k     0
  Scotland 03      45k   26k   15k   11k    3.4k    0.2k    0       0        0   (beyond: painted forest map)
"""
import collections, pathlib, re, struct, sys
from itertools import pairwise
import numpy as np
HERE = pathlib.Path(__file__).parent
sys.path[:0] = [str(HERE.parent)]
from build_roadside import Arch, GAME, POC, DR1, PK, SLOTS   # noqa: E402
import build_trees as bt, objmerge, ego_formats   # noqa: E402

BANDS = [0, 15, 30, 60, 100, 200, 400, 800, 1500, 3000, 6000]
REC = struct.Struct("<II9f3fIfIIIIIffI")


def road_of(xml_bytes):
    gates = ego_formats.read_xml(xml_bytes).find("gates")
    g = np.array([[float(x) for x in q.find("crossing").text.split()] for q in gates])[:, [0, 2]]
    pts = []
    for a, b in pairwise(g):
        n = max(1, int(np.hypot(*(b - a)) // 10))
        pts += [a + (b - a) * k / n for k in range(n)]
    return np.array(pts), float(np.hypot(*np.diff(g, axis=0).T).sum())


def road_dist(p, road, cell=200.0):
    grid = collections.defaultdict(list)
    for i, (x, z) in enumerate(road):
        grid[(int(x // cell), int(z // cell))].append(i)
    keys = np.floor(p / cell).astype(int)
    out, cache = np.empty(len(p)), {}
    for j in range(len(p)):
        k = (keys[j, 0], keys[j, 1])
        if k not in cache:
            idx, r = [], 0
            while not idx and r < 40:
                idx = [i for a in range(k[0] - r, k[0] + r + 1) for b in range(k[1] - r, k[1] + r + 1)
                       if max(abs(a - k[0]), abs(b - k[1])) == r for i in grid.get((a, b), [])]
                r += 1
            idx += [i for a in range(k[0] - r, k[0] + r + 1) for b in range(k[1] - r, k[1] + r + 1)
                    if max(abs(a - k[0]), abs(b - k[1])) == r for i in grid.get((a, b), [])]
            cache[k] = road[idx] if idx else road
        out[j] = np.sqrt(((cache[k] - p[j]) ** 2).sum(1)).min()
    return out


def per_km2(d, w, length):
    return [w[(d >= a) & (d < b)].sum() / (2 * (b - a) * length / 1e6) for a, b in pairwise(BANDS)]


def show(name, vals):
    print(f"{name:34s} " + " ".join(f"{v / 1000:6.1f}k" for v in vals))


def main():
    slot = int(sys.argv[1]) if len(sys.argv) > 1 else 2
    stock = sys.argv[2:]
    rt = f"route_{SLOTS[slot]}"
    road, L = road_of((DR1 / rt / "progress_track.xml").read_bytes())
    print("bands (m):", BANDS)
    # DR1
    types, inst = bt.dr1_trees((DR1 / rt / "trees.bin").read_bytes())
    d1 = objmerge.Pssg(bt.rd(DR1 / "trees.pssg"))
    P, W = [], []
    for ir in inst:
        name = types[ir[0]][0]
        if "dist" in name:
            pos, half = bt.tile_cards(d1, d1.entry[name + " Root"])
            P.append(pos + np.array(ir[11:14])); W.append(np.where(half[:, 0] / half[:, 1] >= 0.6, 7.0, 1.0) * (half[:, 1] >= 2))
        else:
            P.append(np.array([ir[11:14]])); W.append(np.array([1.0]))
    P, W = np.vstack(P), np.concatenate(W)
    show(f"DR1 {rt}", per_km2(road_dist(P[:, [0, 2]], road), W, L))
    # Pikes build
    a = Arch(POC / "pikes" / "usa__pikes_peak.nefs")
    t = a.read(PK + f"route_{slot}/trees.bin")
    recs = [REC.unpack_from(t, 72 + 96 * k) for k in range((len(t) - 72) // 96)]
    pos = np.array([r[11:14] for r in recs if r[12] > -50])
    show(f"Pikes slot {slot}", per_km2(road_dist(pos[:, [0, 2]], road), np.ones(len(pos)), L))
    for s in stock:
        sa = Arch(GAME / "locations" / (s + ".nefs"))
        base = next(x for x in sa.items if x.endswith("/trees_references.xml")).rsplit("/", 1)[0] + "/"
        names = {int(i): n for i, n in re.findall(r'reference_id="(\d+)" filename="([^"]+)"', sa.read(base + "trees_references.xml").decode("utf-8-sig"))}
        r0, L0 = road_of(sa.read(base + "route_0/progress_track.xml"))
        t = sa.read(base + "route_0/trees.bin")
        rr = [REC.unpack_from(t, 72 + 96 * k) for k in range((len(t) - 72) // 96)]
        p = np.array([r[11:14] for r in rr if "dist" not in names.get(r[0], "")])
        show(f"{s} route_0", per_km2(road_dist(p[:, [0, 2]], r0), np.ones(len(p)), L0))


if __name__ == "__main__":
    main()
