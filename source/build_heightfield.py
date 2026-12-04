"""Builds work/grass/landscape.heightfield for Pikes Peak from its terrain mesh (tracksplit.pssg).

The Pikes archive still carried New England's heightfield, i.e. New England's mountains as the ground height of
Pikes. DR2 loads it next to grass.grs and the ground-cover settings.

Format (from New England's and Argentina's files, fitted against their own grass heights to ~1 m):
  'LAND', u32 1, u32 12, 'HMAP', u32 12, u32 payload bytes (= 32 + 2*W*H), u32 2, u32 W, u32 H,
  u32 extent x (m), u32 extent z (m), f32 -centre x, f32 0, f32 -centre z, then W*H float16 heights (m),
  row 0 = north edge (largest z), column 0 = west edge (smallest x); cell = extent / W (~50 m).
  world x = centre x + (col + 0.5 - W/2) * cell ... (sampled at cell centres within the fitting error)

Heights: mean of terrain vertices per 50 m cell; empty cells filled from their neighbours.
Input: work/grass/pikes_tracksplit.pssg (extracted from pikes/base). Never writes game files.
"""
import json, pathlib, struct, sys
import numpy as np
HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import ptree   # noqa: E402

import paths   # noqa: E402
POC = paths.ROOT
SRC = POC / "work" / "grass" / "pikes_tracksplit.pssg"
GRS = POC / "work" / "grass" / "grass_arg.grs"     # rebuild_pikes.py writes it just before (build_grass_grs.py);
                                                   # only its vertex positions feed the check in the report
OUT = POC / "work" / "grass" / "landscape.heightfield"
CELL = 50.0
MARGIN = 500.0


def terrain_points():
    if not SRC.exists():                            # extract the terrain from the last good Pikes build
        import nefs_read
        a = nefs_read.Archive(POC / "pikes" / "base" / "usa__pikes_peak.nefs")
        it = next(i for i in a.items() if i["path"] == "tracks/locations/usa/pikes_peak/tracksplit.pssg")
        with a.path.open("rb") as fh:
            SRC.write_bytes(a.read(it, fh))
    root, _ = ptree.parse(SRC.read_bytes())
    pts = []
    for d in root.of("DATABLOCK"):
        for s in d.of("DATABLOCKSTREAM"):
            if s.s("renderType") == "Vertex" and s.s("dataType") == "float3":
                data = bytes(d.of("DATABLOCKDATA")[0].data)
                n, off, stride = d.u("elementCount"), s.u("offset"), s.u("stride")
                raw = np.frombuffer(data, np.uint8)[: n * stride].reshape(n, stride)[:, off:off + 12]
                pts.append(raw.copy().view(">f4").reshape(n, 3).astype(np.float64))
    return np.concatenate(pts)


def grass_points():
    b = GRS.read_bytes()
    v, g = struct.unpack_from("<II", b, 0)
    offs = np.frombuffer(b, "<u4", sum(struct.unpack_from(f"<{g}I", b, 8)), 8 + 4 * g)
    out = []
    for o in offs[::3]:
        nv, = struct.unpack_from("<H", b, o)
        bb = np.array(struct.unpack_from("<6f", b, o + 12))
        V = np.frombuffer(b, np.uint8, 20 * nv, o + 36).reshape(nv, 20)
        q = V[:, 0:4].copy().view("<u2").astype(float)
        out.append(np.stack([bb[0] + q[:, 0] / 65535 * (bb[3] - bb[0]), bb[1] + V[:, 4] / 255 * (bb[4] - bb[1]),
                             bb[2] + q[:, 1] / 65535 * (bb[5] - bb[2])], 1))
    return np.concatenate(out)


def main():
    P = terrain_points()
    P = P[np.isfinite(P).all(1)]
    lo, hi = P[:, [0, 2]].min(0) - MARGIN, P[:, [0, 2]].max(0) + MARGIN
    W, H = (int(np.ceil((hi[0] - lo[0]) / CELL)), int(np.ceil((hi[1] - lo[1]) / CELL)))
    EX, EZ = int(round(W * CELL)), int(round(H * CELL))
    cx, cz = (lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2
    # cell indices (row 0 = north)
    col = np.floor((P[:, 0] - (cx - EX / 2)) / CELL).astype(int).clip(0, W - 1)
    row = np.floor(((cz + EZ / 2) - P[:, 2]) / CELL).astype(int).clip(0, H - 1)
    s = np.zeros((H, W)); n = np.zeros((H, W))
    np.add.at(s, (row, col), P[:, 1]); np.add.at(n, (row, col), 1)
    h = np.where(n > 0, s / np.maximum(n, 1), np.nan)
    filled_from_data = int((n > 0).sum())
    while np.isnan(h).any():                       # grow known heights into empty cells
        pad = np.pad(h, 1, constant_values=np.nan)
        nb = np.stack([pad[1:-1, :-2], pad[1:-1, 2:], pad[:-2, 1:-1], pad[2:, 1:-1]])
        cnt = (~np.isnan(nb)).sum(0)
        avg = np.nansum(nb, 0) / np.maximum(cnt, 1)
        h = np.where(np.isnan(h) & (cnt > 0), avg, h)
    h = np.clip(h, 0, None)                        # stock files hold no negative heights
    payload = struct.pack("<5I3f", 2, W, H, EX, EZ, -cx, 0.0, -cz) + h.astype("<f2").tobytes()
    out = b"LAND" + struct.pack("<II", 1, 12) + b"HMAP" + struct.pack("<II", 12, len(payload)) + payload
    OUT.write_bytes(out)
    # check: sample (bilinear, cell centres, the mapping fitted on the stock files) at the converted grass vertices
    G = grass_points()
    cell = EX / W
    c = (G[:, 0] - (cx - EX / 2)) / cell - 0.5
    r = ((cz + EZ / 2) - G[:, 2]) / cell - 0.5
    hh = h.astype(np.float16).astype(float)
    r0, c0 = np.floor(r).astype(int), np.floor(c).astype(int); fr, fc = r - r0, c - c0
    samp = hh[r0, c0] * (1 - fr) * (1 - fc) + hh[r0, c0 + 1] * (1 - fr) * fc + hh[r0 + 1, c0] * fr * (1 - fc) + hh[r0 + 1, c0 + 1] * fr * fc
    err = np.abs(samp - G[:, 1])
    rep = dict(W=W, H=H, extent=[EX, EZ], centre=[round(cx, 2), round(cz, 2)], terrain_vertices=len(P),
               cells_with_data=filled_from_data, height_range=[round(float(h.min()), 1), round(float(h.max()), 1)],
               grass_check=dict(median_error_m=round(float(np.median(err)), 2), p95_error_m=round(float(np.percentile(err, 95)), 2)),
               bytes=len(out))
    (OUT.parent / "heightfield_report.json").write_text(json.dumps(rep, indent=2))
    print(json.dumps(rep, indent=2))


if __name__ == "__main__":
    main()
