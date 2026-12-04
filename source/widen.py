"""Plans wider REST walls for one DR1 route: per gate and side, current wall, tree belt and ground edge."""
import struct, sys, json
import numpy as np
import convert, ego_formats, cqtc

def plan(RT):
    root = ego_formats.read_xml((convert.PP / RT / "progress_track.xml").read_bytes())
    C, Lp = [], []
    for g in root.find("gates"):
        C.append([float(x) for x in g.find("crossing").text.split()]); Lp.append([float(x) for x in g.find("left").text.split()])
    C, Lp = np.array(C), np.array(Lp)
    N = len(C)
    side_dir = Lp[:, [0, 2]] - C[:, [0, 2]]
    side_dir /= np.linalg.norm(side_dir, axis=1, keepdims=True)
    def lateral(P):
        out_l = np.empty(len(P)); out_i = np.empty(len(P), int)
        for a in range(0, len(P), 20000):
            Q = P[a:a + 20000]
            d = ((Q[:, None, [0, 2]] - C[None, :, [0, 2]]) ** 2).sum(-1)
            i = d.argmin(1)
            out_i[a:a + 20000] = i
            out_l[a:a + 20000] = ((Q[:, [0, 2]] - C[i][:, [0, 2]]) * side_dir[i]).sum(1)
        return out_l, out_i
    def per_gate(lat, idx, side, fn, window, default=np.nan):
        sel = (lat > 0) if side > 0 else (lat < 0)
        vals = [[] for _ in range(N)]
        for l, i in zip(np.abs(lat[sel]), idx[sel]):
            vals[i].append(l)
        out = np.full(N, default)
        for i in range(N):
            pool = [v for j in range(max(0, i - window), min(N, i + window + 1)) for v in vals[j]]
            if pool:
                out[i] = fn(pool)
        return out
    # current REST
    b = (convert.STAGE / RT / "resetlines.cqtc").read_bytes()
    ver, cnt = struct.unpack_from("<II", b, 0)
    rest = None
    for i in range(cnt):
        off, size = struct.unpack_from("<QQ", b, 8 + 28 * i)
        if b[8 + 28 * i + 16:8 + 28 * i + 20] == b"REST":
            rest = cqtc.decode(b[off:off + size])
    rl, ri = lateral(rest["verts"])
    # trees
    tb = (convert.STAGE / RT / "trees.bin").read_bytes()
    n = (len(tb) - 72) // 96
    T = np.array([struct.unpack_from("<3f", tb, 72 + 96 * k + 44) for k in range(n)])
    T = T[T[:, 1] > -50]
    tl, ti = lateral(T)
    keep = (np.abs(tl) > 3) & (np.abs(tl) < 80)
    tl, ti = tl[keep], ti[keep]
    # ground collision vertices from the converted DR2 track.jpk
    j = (convert.STAGE / RT / "track.jpk").read_bytes()
    nleaf = struct.unpack_from("<I", j, 0x10)[0] if False else None
    G = []
    cnt_ = (struct.unpack_from("<I", j, 0x20 + 8)[0] - 0x20) // 32 if False else None
    p = 0x20
    while p + 32 <= len(j):
        nm, sz, off, sz2 = struct.unpack_from("<IIII", j, p)
        if sz == 0 or off >= len(j) or sz != sz2:
            break
        leaf = j[off:off + sz]
        if leaf[0x60:0x64] != b"VCQT":
            break
        nv = struct.unpack_from("<i", leaf, 0x1c)[0]
        bias = struct.unpack_from("<4f", leaf, 0x70); scl = struct.unpack_from("<4f", leaf, 0x80)
        v = np.frombuffer(leaf, np.float32, nv * 4, 0x90).reshape(nv, 4)[::7]
        G.append(np.stack([bias[0] + v[:, 0] * scl[0], v[:, 1], bias[2] + v[:, 2] * scl[2]], 1))
        p += 32
    G = np.concatenate(G)
    gl, gi = lateral(G)
    report = {}
    plan = {}
    for side, name in ((1, "left"), (-1, "right")):
        cur = per_gate(rl, ri, side, lambda v: float(np.median(v)), 2)
        near = per_gate(tl, ti, side, lambda v: float(np.percentile(v, 10)), 8)
        far = per_gate(tl, ti, side, lambda v: float(np.percentile(v, 90)), 8)
        edge = per_gate(gl, gi, side, lambda v: float(np.percentile(v, 98)), 4)
        target = np.fmax(near + 0.5 * (far - near), near + 8.0)   # half the tree belt, and at least 8 m past the first trees
        want = np.where(np.isnan(target), cur, np.fmax(cur, target))
        cap = edge - 8.0
        want = np.where(np.isnan(cap), cur, np.fmin(want, np.fmax(cur, cap)))
        want = np.where(np.isnan(cur), np.nan, want)
        # smooth: rolling max over +-3 gates then rolling mean over +-5
        w2 = np.array([np.nanmax(want[max(0, i - 3):i + 4]) if not np.all(np.isnan(want[max(0, i - 3):i + 4])) else np.nan for i in range(N)])
        w3 = np.array([np.nanmean(w2[max(0, i - 5):i + 6]) if not np.all(np.isnan(w2[max(0, i - 5):i + 6])) else np.nan for i in range(N)])
        shift = np.where(np.isnan(cur) | np.isnan(w3), 0.0, np.clip(w3 - cur, 0, 30))
        plan[name] = shift.tolist()
        q = lambda a: np.nanpercentile(a, [10, 50, 90]).round(1).tolist()
        report[name] = dict(current=q(cur), tree_near=q(near), tree_far=q(far), ground_edge=q(edge), shift=q(shift),
                            new=q(np.where(np.isnan(cur), np.nan, cur + shift)), gates_moved=int((shift > 0.5).sum()), gates=N)
    print(json.dumps(report, indent=1))
    return dict(report=report, plan=plan, side_dir=side_dir, lateral=lateral, cqtc_rest=rest, centre=C)


def apply(RT):
    """Moves REST vertices outward by the planned per-gate shift and rebuilds the section and its tree."""
    P = plan(RT)
    b = (convert.STAGE / RT / "resetlines.cqtc").read_bytes()
    ver, cnt = struct.unpack_from("<II", b, 0)
    assert ver == 3
    secs = []
    for i in range(cnt):
        off, size = struct.unpack_from("<QQ", b, 8 + 28 * i)
        secs.append([b[8 + 28 * i + 16:8 + 28 * i + 20], struct.unpack_from("<Q", b, 8 + 28 * i + 20)[0], b[off:off + size]])
    for sec in secs:
        if sec[0] != b"REST":
            continue
        d = cqtc.decode(sec[2])
        V = d["verts"].copy()
        lat, idx = P["lateral"](V)
        left, right = np.array(P["plan"]["left"]), np.array(P["plan"]["right"])
        shift = np.where(lat > 0, left[idx], right[idx])
        # move straight away from the nearest centreline point, so the distance to the road only grows
        Cxz = P["centre"][idx][:, [0, 2]]
        rel = V[:, [0, 2]] - Cxz
        r = np.linalg.norm(rel, axis=1, keepdims=True)
        V0 = V.copy()
        for _ in range(8):
            V[:, [0, 2]] = Cxz + rel / np.maximum(r, 1e-6) * (r + shift[:, None])
            lat2, _i2 = P["lateral"](V)
            bad = np.abs(lat2) < np.abs(lat) - 0.05     # nearer another stretch of road, e.g. inside a hairpin
            if not bad.any():
                break
            shift = np.where(bad, shift * 0.5, shift)
        shift = np.where(bad, 0.0, shift)
        V[:, [0, 2]] = Cxz + rel / np.maximum(r, 1e-6) * (r + shift[:, None])
        sec[2] = cqtc.encode(None, V, d["tris"], d["mats"])
        moved = float(np.percentile(shift[shift > 0], 50)) if (shift > 0).any() else 0.0
        print(f"  REST {RT}: {int((shift > 0.5).sum())} of {len(V)} vertices moved, median {moved:.1f} m, max {shift.max():.1f} m")
    head_len = 8 + 28 * len(secs)
    table, body, pos = struct.pack("<II", 3, len(secs)), b"", head_len
    for tag, mask, data in secs:
        pad = (-pos) % 16
        body += bytes(pad); pos += pad
        table += struct.pack("<QQ", pos, len(data)) + tag + struct.pack("<Q", mask)
        body += data; pos += len(data)
    (convert.STAGE / RT / "resetlines.cqtc").write_bytes(table + body)
    return P["report"]


if __name__ == "__main__":
    import json
    print(json.dumps(plan(sys.argv[1] if len(sys.argv) > 1 else "route_2")["report"], indent=1))
