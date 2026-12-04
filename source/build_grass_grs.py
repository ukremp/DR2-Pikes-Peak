"""Converts DR1's Pikes Peak grass.grs (version 7) to DR2's layout (version 15). Writes work/grass/grass.grs.

Both files describe where grass grows as many small triangle meshes ("blocks", ~16 m across, <= 256 vertices);
the game scatters the ground-cover types of ground_cover.xml over each triangle.

DR1 (v7):  u32 7, u32 8 (types), u32 nblocks, u32 0, 905 floats (DR1-only type/variant tables, not needed),
           u32 offset[nblocks], u32 0, then blocks:
             u16 nvert, u16 ntri, 12 zero bytes, f32 bbox min xyz, max xyz              (40 bytes)
             vertex x8: u16 x, u16 z (0..65535 across the bbox), u8 y (0..255), u8 weight, u16 RGB565 tint
             triangle x4: u8 i0, i1, i2, u8 0x87 | type << 3                                (type 0..7)
DR2 (v15): u32 15, u32 ngroups, u32 blocks per group[ngroups], u32 offset[nblocks], blocks (16-byte aligned):
             u16 nvert, u16 ntri, 8 zero bytes, f32 bbox min xyz, max xyz                   (36 bytes)
             vertex x20: u16 x, u16 z, u8 y, u8 1, u16 0x8410 (neutral grey), f32 normal xyz
             triangle x4: u8 i0, i1, i2, u8 type index (0 = first <type> of ground_cover.xml)

Positions copy across unchanged (same quantisation). Normals are computed from the triangles. DR1's per-vertex
weight and tint have no DR2 counterpart (New England uses 1 / 0x8410 everywhere) and are dropped. Never writes
game files.

  python build_grass_grs.py [OUT] [TYPEMAP]     TYPEMAP: comma list, DR2 type index for DR1 types 0..7
                                                 (default identity: DR1 type k -> the k-th <type> of the xml)
"""
import collections, hashlib, json, pathlib, struct, sys
import numpy as np

import paths
POC = paths.ROOT
SRC = paths.DR1 / "tracks/locations/usa/pikes_peak/grass.grs"
OUT = POC / "work" / "grass" / "grass.grs"
MAX_GROUP = 1500                                     # stock groups hold 14..1798 blocks


def read_dr1(b):
    ver, ntypes, n, zero = struct.unpack_from("<4I", b, 0)
    assert (ver, ntypes, zero) == (7, 8, 0), (ver, ntypes, zero)
    tab = 0x10 + 905 * 4
    offs = np.frombuffer(b, "<u4", n, tab)
    assert offs[0] == tab + 4 * n + 4 and struct.unpack_from("<I", b, tab + 4 * n)[0] == 0
    blocks = []
    for o in offs:
        nv, nt = struct.unpack_from("<HH", b, o)
        assert b[o + 4:o + 16] == bytes(12)
        bb = np.array(struct.unpack_from("<6f", b, o + 16), np.float64)
        V = np.frombuffer(b, np.uint8, 8 * nv, o + 40).reshape(nv, 8)
        T = np.frombuffer(b, np.uint8, 4 * nt, o + 40 + 8 * nv).reshape(nt, 4)
        assert (T[:, :3] < nv).all() and ((T[:, 3] & 0x87) == 0x87).all()
        blocks.append((bb, V, T))
    return blocks


def normals(bb, V, T):
    q = np.stack([V[:, 0:2].copy().view("<u2")[:, 0], V[:, 2:4].copy().view("<u2")[:, 0]], 1).astype(np.float64)
    lo, hi = bb[:3], bb[3:]
    p = np.empty((len(V), 3))
    p[:, 0] = lo[0] + q[:, 0] / 65535 * (hi[0] - lo[0])
    p[:, 2] = lo[2] + q[:, 1] / 65535 * (hi[2] - lo[2])
    p[:, 1] = lo[1] + V[:, 4] / 255 * (hi[1] - lo[1])
    acc = np.zeros((len(V), 3))
    i0, i1, i2 = (T[:, k].astype(int) for k in range(3))
    fn = np.cross(p[i1] - p[i0], p[i2] - p[i0])
    fn[fn[:, 1] < 0] *= -1                          # grass faces up whatever the winding
    for i in (i0, i1, i2):
        np.add.at(acc, i, fn)
    ln = np.linalg.norm(acc, axis=1)
    out = np.tile([0.0, 1.0, 0.0], (len(V), 1))
    ok = ln > 1e-9
    out[ok] = acc[ok] / ln[ok, None]
    return out


def block_dr2(bb, V, T, tmap):
    nv, nt = len(V), len(T)
    n = normals(bb, V, T)
    vx = np.zeros((nv, 20), np.uint8)
    vx[:, 0:5] = V[:, 0:5]
    vx[:, 5] = 1
    vx[:, 6:8] = np.frombuffer(struct.pack("<H", 0x8410), np.uint8)
    vx[:, 8:20] = n.astype("<f4").view(np.uint8).reshape(nv, 12)
    tr = T.copy()
    tr[:, 3] = tmap[(T[:, 3] >> 3) & 7]
    body = struct.pack("<HHII6f", nv, nt, 0, 0, *bb) + vx.tobytes() + tr.tobytes()
    return body + bytes(-len(body) % 16)


def main():
    b = SRC.read_bytes()
    blocks = read_dr1(b)
    out_path = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else OUT
    tmap = np.array([int(x) for x in sys.argv[2].split(",")] if len(sys.argv) > 2 else range(8), np.uint8)
    assert len(tmap) == 8
    k = -(-len(blocks) // MAX_GROUP)
    groups = [list(a) for a in np.array_split(np.arange(len(blocks)), k)]   # consecutive runs, DR1 order kept
    order = [i for g in groups for i in g]
    assert order == list(range(len(blocks)))
    head = struct.pack("<II", 15, len(groups)) + struct.pack(f"<{len(groups)}I", *map(len, groups))
    start = len(head) + 4 * len(order)
    start += -start % 16
    bodies, offs, pos = [], [], start
    for i in order:
        d = block_dr2(*blocks[i], tmap); offs.append(pos); bodies.append(d); pos += len(d)
    out = head + struct.pack(f"<{len(offs)}I", *offs)
    out += bytes(start - len(out)) + b"".join(bodies)
    # ---- verify: re-read the DR2 file, compare positions/triangles with DR1
    v, ng = struct.unpack_from("<II", out, 0)
    sizes = struct.unpack_from(f"<{ng}I", out, 8)
    o2 = np.frombuffer(out, "<u4", sum(sizes), 8 + 4 * ng)
    types = collections.Counter()
    for j, i in enumerate(order):
        bb, V, T = blocks[i]; o = o2[j]
        nv, nt = struct.unpack_from("<HH", out, o)
        assert (nv, nt) == (len(V), len(T)) and np.allclose(struct.unpack_from("<6f", out, o + 12), bb.astype(np.float32))
        V2 = np.frombuffer(out, np.uint8, 20 * nv, o + 36).reshape(nv, 20)
        T2 = np.frombuffer(out, np.uint8, 4 * nt, o + 36 + 20 * nv).reshape(nt, 4)
        assert (V2[:, :5] == V[:, :5]).all() and (T2[:, :3] == T[:, :3]).all()
        assert (T2[:, 3] == tmap[(T[:, 3] >> 3) & 7]).all()
        nn = np.linalg.norm(V2[:, 8:20].copy().view("<f4"), axis=1)
        assert np.allclose(nn, 1, atol=1e-4)
        types.update(T2[:, 3].tolist())
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_bytes(out)
    rep = dict(out=str(out_path), type_map=tmap.tolist(), blocks=len(order), groups=list(map(len, groups)), vertices=int(sum(len(x[1]) for x in blocks)),
               triangles=int(sum(len(x[2]) for x in blocks)), triangle_types=dict(sorted(types.items())),
               bytes=len(out), sha256=hashlib.sha256(out).hexdigest())
    out_path.with_suffix(".json").write_text(json.dumps(rep, indent=2))
    print(json.dumps(rep, indent=2))


if __name__ == "__main__":
    main()
