"""Reads and writes one .cqtc collision section (reset walls), as DR2 parses it.

Layout (FUN_140dce8a0, FUN_140df36c0, FUN_140df4830, FUN_140df66a0, FUN_140de02c0):
  +0x00 bbox min x,y,z  +0x0c bbox max x,y,z (floats)
  +0x18 tris  +0x1c verts  +0x20 materials  +0x24 verts off  +0x28 tree off  +0x2c tris off  +0x30 extra off
  +0x34 material codes, 4 bytes each
  verts: 8 bytes big-endian, x 24 bit, y 16 bit, z 24 bit, as fractions of the bbox
  tris:  7 bytes: base vertex (24 bit), b3 high nibble and b4 give v1 - base, b3 low nibble and b5 give
         v2 - base, b6 material index
  tree:  3-byte nodes over the bbox x/z square, root first. Value < 0x800000: internal, children at
         node indices value+0..3 = (low x, high z), (high x, high z), (low x, low z), (high x, low z).
         0xffffff: empty. Otherwise a leaf, (value & 0x7fffff) is a byte offset into extra, where a
         24-bit first triangle sits; if its top bit is clear, big-endian 16-bit deltas follow, each
         added to the first triangle, the last one with its top bit set.
"""
import struct
import numpy as np


def decode(s):
    bb = struct.unpack_from("<6f", s, 0)
    nt, nv, nm, v_off, tree_off, tri_off, extra_off = struct.unpack_from("<7i", s, 0x18)
    mats = [s[0x34 + 4 * i:0x38 + 4 * i] for i in range(nm)]
    raw = np.frombuffer(s, np.uint8, nv * 8, v_off).reshape(nv, 8).astype(np.int64)
    q = np.stack([(raw[:, 0] << 16) | (raw[:, 1] << 8) | raw[:, 2],
                  (raw[:, 3] << 8) | raw[:, 4],
                  (raw[:, 5] << 16) | (raw[:, 6] << 8) | raw[:, 7]], 1)
    lo = np.array(bb[:3]); hi = np.array(bb[3:])
    verts = q / np.array([2**24, 2**16, 2**24]) * (hi - lo) + lo
    tris = []
    for t in range(nt):
        p = tri_off + 7 * t
        base = (s[p] << 16) | (s[p + 1] << 8) | s[p + 2]
        tris.append((base, base + s[p + 4] + ((s[p + 3] & 0xF0) << 4), base + s[p + 5] + ((s[p + 3] & 0x0F) << 8), s[p + 6]))
    return dict(bbox=bb, verts=verts, quant=q, tris=tris, mats=mats, tree=s[tree_off:tri_off], extra=s[extra_off:],
                tree_off=tree_off, extra_off=extra_off, raw=s)


def leaf_tris(sec, x, z):
    """Triangles the game would test at point x,z, by walking the stored tree."""
    s = sec["raw"]
    bb = sec["bbox"]
    box = [bb[0], bb[2], bb[3], bb[5]]   # min x, min z, max x, max z
    if not (box[0] <= x <= box[2] and box[1] <= z <= box[3]):
        return set()
    tree, extra = sec["tree_off"], sec["extra_off"]
    node = 0
    while True:
        p = tree + 3 * node
        v = (s[p] << 16) | (s[p + 1] << 8) | s[p + 2]
        if v == 0xFFFFFF:
            return set()
        if v >= 0x800000:
            o = extra + (v & 0x7FFFFF)
            e = (s[o] << 16) | (s[o + 1] << 8) | s[o + 2]
            first = e & 0x7FFFFF
            out = {first}
            if e < 0x800000:
                o += 3
                while True:
                    d = (s[o] << 8) | s[o + 1]
                    out.add((d & 0x7FFF) + first)
                    o += 2
                    if d >= 0x8000:
                        break
            return out
        hx, hz = (box[2] - box[0]) / 2, (box[3] - box[1]) / 2
        cx = 1 if x >= box[0] + hx else 0
        cz = 0 if z >= box[1] + hz else 2
        c = cx | cz
        if c & 1: box[0] += hx
        else: box[2] -= hx
        if c & 2: box[3] -= hz
        else: box[1] += hz
        node = v + c


def encode(head_tail, verts, tris, mats, max_leaf=24, max_depth=12):
    """Builds a section from float vertices and (a, b, c, material) triangles. head_tail is unused bytes kept
    for symmetry. Vertex order inside a triangle is rotated so the lowest index comes first, which keeps winding."""
    verts = np.asarray(verts, float)
    lo = verts.min(0) - 0.05
    hi = verts.max(0) + 0.05
    span = hi - lo
    q = np.floor((verts - lo) / span * np.array([2**24, 2**16, 2**24]) + 0.5).astype(np.int64)
    q = np.minimum(q, [2**24 - 1, 2**16 - 1, 2**24 - 1])
    # sort vertices? keep order; tris need v1 - base < 4096 and v2 - base < 4096
    tri_rows = []
    for a, b, c, m in tris:
        rot = [(a, b, c), (b, c, a), (c, a, b)]
        a, b, c = min(rot, key=lambda r: r[0])
        assert b - a < 4096 and c - a < 4096 and b >= a and c >= a, (a, b, c)
        tri_rows.append((a, b, c, m))
    vbytes = bytearray()
    for x, y, z in q:
        vbytes += int(x).to_bytes(3, "big") + int(y).to_bytes(2, "big") + int(z).to_bytes(3, "big")
    tbytes = bytearray()
    for a, b, c, m in tri_rows:
        d1, d2 = b - a, c - a
        tbytes += a.to_bytes(3, "big") + bytes([((d1 >> 8) << 4) | (d2 >> 8), d1 & 0xFF, d2 & 0xFF, m])
    # quadtree over x/z, using each triangle's x/z bounds (as decoded from the quantised vertices)
    dq = q / np.array([2**24, 2**16, 2**24]) * span + lo
    tb = np.array([[dq[[a, b, c], 0].min(), dq[[a, b, c], 2].min(), dq[[a, b, c], 0].max(), dq[[a, b, c], 2].max()] for a, b, c, _ in tri_rows])
    nodes = [None]          # node values, root at 0
    extra = bytearray()

    def leaf(ids):
        if not ids:
            return 0xFFFFFF
        ids = sorted(ids)
        first = ids[0]
        assert first < 0x800000 and ids[-1] - first < 0x8000
        off = len(extra)
        assert off < 0x800000
        if len(ids) == 1:
            extra.extend((first | 0x800000).to_bytes(3, "big"))
        else:
            extra.extend(first.to_bytes(3, "big"))
            for k, t in enumerate(ids[1:]):
                d = t - first
                extra.extend((d | (0x8000 if k == len(ids) - 2 else 0)).to_bytes(2, "big"))
        return 0x800000 | off

    def build(idx, ids, box, depth):
        if len(ids) <= max_leaf or depth >= max_depth:
            nodes[idx] = leaf(ids)
            return
        base = len(nodes)
        assert base < 0x800000
        nodes.extend([None] * 4)
        nodes[idx] = base
        hx, hz = (box[2] - box[0]) / 2, (box[3] - box[1]) / 2
        for c in range(4):
            b = list(box)
            if c & 1: b[0] += hx
            else: b[2] -= hx
            if c & 2: b[3] -= hz
            else: b[1] += hz
            sub = [t for t in ids if tb[t, 0] <= b[2] and tb[t, 2] >= b[0] and tb[t, 1] <= b[3] and tb[t, 3] >= b[1]]
            build(base + c, sub, b, depth + 1)

    build(0, list(range(len(tri_rows))), [lo[0], lo[2], hi[0], hi[2]], 0)
    tree = b"".join(v.to_bytes(3, "big") for v in nodes)
    nm = len(mats)
    v_off = 0x34 + 4 * nm
    tree_off = v_off + len(vbytes)
    tri_off = tree_off + len(tree)
    extra_off = tri_off + len(tbytes)
    head = struct.pack("<6f7i", *lo, *hi, len(tri_rows), len(q), nm, v_off, tree_off, tri_off, extra_off) + b"".join(mats)
    return head + bytes(vbytes) + tree + bytes(tbytes) + bytes(extra)


def tri_xz_contains(sec, t, x, z):
    a, b, c, _ = sec["tris"][t]
    V = sec["verts"]
    xs = V[[a, b, c], 0]; zs = V[[a, b, c], 2]
    return xs.min() <= x <= xs.max() and zs.min() <= z <= zs.max()
