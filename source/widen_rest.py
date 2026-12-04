"""Widens the REST (instant reset) walls of Pikes stages, the way widen.py did for Sector 1, but reading everything
from the current Pikes archive instead of the old convert.py stage folder. Writes work/resets/route_N/resetlines.cqtc.

  python widen_rest.py ARCHIVE SLOT[,SLOT...]        resetlines.cqtc is taken from work/resets/route_N (the
                                                    DRES-free files of build_resets.py) and overwritten there

Per gate and side: target = at least half way into the tree belt and at least 8 m past the first trees, and at
least MIN_PAST_EDGE m past the road gate edge (above the treeline there are no trees to go by), capped
8 m inside the ground mesh edge; never moved inwards; smoothed (rolling max +-3 gates, mean +-5); vertices move
straight away from the nearest centreline point and back off where that would bring them nearer another stretch
of road (hairpins). Inputs per slot: progress_track.xml (gates), trees.bin, track.jpk (ground). Never writes
game files.
"""
import json, pathlib, struct, sys
import numpy as np
HERE = pathlib.Path(__file__).parent
sys.path[:0] = [str(HERE)]
import paths   # noqa: E402
import nefs_read, cqtc, ego_formats   # noqa: E402

POC = paths.ROOT
WORK = POC / "work" / "resets"
MIN_PAST_EDGE = 10.0          # Sector 1 after widen.py: REST >= 13.6 m past the gate edge on 90% of gates


def sections(b):
    ver, cnt = struct.unpack_from("<II", b, 0)
    assert ver == 3
    out = []
    for i in range(cnt):
        off, size = struct.unpack_from("<QQ", b, 8 + 28 * i)
        out.append([b[8 + 28 * i + 16:8 + 28 * i + 20], struct.unpack_from("<Q", b, 8 + 28 * i + 20)[0], b[off:off + size]])
    return out


def ground(j):
    G, p = [], 0x20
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
    return np.concatenate(G)


def widen(gates_xml, trees, jpk, resets):
    root = ego_formats.read_xml(gates_xml)
    g0 = root.find("gates")
    if g0 is None:
        g0 = root.find("routes").find("route").find("gates")
    C = np.array([[float(x) for x in g.find("crossing").text.split()] for g in g0])
    Lp = np.array([[float(x) for x in g.find("left").text.split()] for g in g0])
    Rp = np.array([[float(x) for x in g.find("right").text.split()] for g in g0])
    half = {1: np.linalg.norm((Lp - C)[:, [0, 2]], axis=1), -1: np.linalg.norm((Rp - C)[:, [0, 2]], axis=1)}
    N = len(C)
    sd = Lp[:, [0, 2]] - C[:, [0, 2]]; sd /= np.linalg.norm(sd, axis=1, keepdims=True)

    def lateral(P):
        out_l = np.empty(len(P)); out_i = np.empty(len(P), int)
        for a in range(0, len(P), 20000):
            Q = P[a:a + 20000]
            i = ((Q[:, None, [0, 2]] - C[None, :, [0, 2]]) ** 2).sum(-1).argmin(1)
            out_i[a:a + 20000] = i
            out_l[a:a + 20000] = ((Q[:, [0, 2]] - C[i][:, [0, 2]]) * sd[i]).sum(1)
        return out_l, out_i

    def per_gate(lat, idx, side, fn, window):
        sel = (lat > 0) if side > 0 else (lat < 0)
        vals = [[] for _ in range(N)]
        for l, i in zip(np.abs(lat[sel]), idx[sel]):
            vals[i].append(l)
        out = np.full(N, np.nan)
        for i in range(N):
            pool = [v for j in range(max(0, i - window), min(N, i + window + 1)) for v in vals[j]]
            if pool:
                out[i] = fn(pool)
        return out

    secs = sections(resets)
    rest_i = next(k for k, s in enumerate(secs) if s[0] == b"REST")
    rest = cqtc.decode(secs[rest_i][2])
    rl, ri = lateral(rest["verts"])
    n = (len(trees) - 72) // 96
    T = np.array([struct.unpack_from("<3f", trees, 72 + 96 * k + 44) for k in range(n)])
    T = T[T[:, 1] > -50]
    tl, ti = lateral(T)
    keep = (np.abs(tl) > 3) & (np.abs(tl) < 80)
    tl, ti = tl[keep], ti[keep]
    gl, gi = lateral(ground(jpk))
    plan, report = {}, {}
    for side, name in ((1, "left"), (-1, "right")):
        cur = per_gate(rl, ri, side, lambda v: float(np.median(v)), 2)
        near = per_gate(tl, ti, side, lambda v: float(np.percentile(v, 10)), 8)
        far = per_gate(tl, ti, side, lambda v: float(np.percentile(v, 90)), 8)
        edge = per_gate(gl, gi, side, lambda v: float(np.percentile(v, 98)), 4)
        target = np.fmax(np.fmax(near + 0.5 * (far - near), near + 8.0), half[side] + MIN_PAST_EDGE)
        want = np.where(np.isnan(target), cur, np.fmax(cur, target))
        cap = edge - 8.0
        want = np.where(np.isnan(cap), cur, np.fmin(want, np.fmax(cur, cap)))
        want = np.where(np.isnan(cur), np.nan, want)
        w2 = np.array([np.nanmax(want[max(0, i - 3):i + 4]) if not np.all(np.isnan(want[max(0, i - 3):i + 4])) else np.nan for i in range(N)])
        w3 = np.array([np.nanmean(w2[max(0, i - 5):i + 6]) if not np.all(np.isnan(w2[max(0, i - 5):i + 6])) else np.nan for i in range(N)])
        shift = np.where(np.isnan(cur) | np.isnan(w3), 0.0, np.clip(w3 - cur, 0, 30))
        plan[name] = shift
        q = lambda a: np.nanpercentile(a, [10, 50, 90]).round(1).tolist()
        report[name] = dict(current=q(cur), new=q(np.where(np.isnan(cur), np.nan, cur + shift)), gates_moved=int((shift > 0.5).sum()), gates=N)
    V = rest["verts"].copy()
    lat, idx = lateral(V)
    shift = np.where(lat > 0, plan["left"][idx], plan["right"][idx])
    Cxz = C[idx][:, [0, 2]]
    rel = V[:, [0, 2]] - Cxz
    r = np.linalg.norm(rel, axis=1, keepdims=True)
    for _ in range(8):
        V[:, [0, 2]] = Cxz + rel / np.maximum(r, 1e-6) * (r + shift[:, None])
        lat2, _ = lateral(V)
        bad = np.abs(lat2) < np.abs(lat) - 0.05
        if not bad.any():
            break
        shift = np.where(bad, shift * 0.5, shift)
    shift = np.where(bad, 0.0, shift)
    V[:, [0, 2]] = Cxz + rel / np.maximum(r, 1e-6) * (r + shift[:, None])
    secs[rest_i][2] = cqtc.encode(None, V, rest["tris"], rest["mats"])
    report["vertices_moved"] = int((shift > 0.5).sum()); report["vertices"] = len(V)
    report["median_move_m"] = round(float(np.median(shift[shift > 0.5])), 1) if (shift > 0.5).any() else 0.0
    head_len = 8 + 28 * len(secs)
    table, body, pos = struct.pack("<II", 3, len(secs)), b"", head_len
    for tag, mask, data in secs:
        pad = (-pos) % 16
        body += bytes(pad); pos += pad
        table += struct.pack("<QQ", pos, len(data)) + tag + struct.pack("<Q", mask)
        body += data; pos += len(data)
    out = table + body
    chk = cqtc.decode(sections(out)[rest_i][2])           # re-read: same triangles, moved vertices
    assert len(chk["tris"]) == len(rest["tris"]) and np.abs(chk["verts"] - V).max() < 0.5
    return out, report


def main():
    a = nefs_read.Archive(pathlib.Path(sys.argv[1]))
    slots = [int(s) for s in sys.argv[2].split(",")]
    items = {i["path"]: i for i in a.items()}
    rep = {}
    with a.path.open("rb") as fh:
        rd = lambda slot, f: a.read(items[f"tracks/locations/usa/pikes_peak/route_{slot}/{f}"], fh)
        for slot in slots:
            p = WORK / f"route_{slot}" / "resetlines.cqtc"
            out, r = widen(rd(slot, "progress_track.xml"), rd(slot, "trees.bin"), rd(slot, "track.jpk"), p.read_bytes())
            p.write_bytes(out)
            rep[f"route_{slot}"] = r
            print(f"route_{slot}:", json.dumps(r))
    (WORK / "widen_report.json").write_text(json.dumps(rep, indent=2))


if __name__ == "__main__":
    main()
