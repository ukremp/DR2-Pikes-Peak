"""DR1 Pikes Peak's backdrop rock clusters (pke_rocks_sec_*_dist_*, pikes_peak_distant_rock_*, pke_fea_rock_*):
each is one baked mesh of many separate boulders. pieces(name) returns the boulders, in the cluster's own model
space, as rows (centre x, y, z, size x, y, z). Only positions and sizes are read; no DR1 geometry is used."""
import gzip, pathlib, re, sys
import numpy as np
HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import objmerge   # noqa: E402

import paths   # noqa: E402
DR1 = paths.DR1 / "tracks/locations/usa/pikes_peak"
CLUSTER = re.compile(r"pke_rocks_sec_\d+_dist_\d+|pikes_peak_distant_rock_\d+|pke_fea_rock_[a-e]")
_files = {}


def _rd(p):
    b = p.read_bytes()
    return gzip.decompress(b) if b[:2] == b"\x1f\x8b" else b


def _pssg(rel):
    if rel not in _files:
        _files[rel] = objmerge.Pssg(_rd(DR1 / rel))
    return _files[rel]


def _triangles(d, root_id):
    tris = []
    for rsi in d.entry[root_id].walk():
        if rsi.t != "RENDERSTREAMINSTANCE" or not rsi.s("indices"):
            continue
        rds = next(n for n in d.entry[rsi.s("indices")[1:]].walk() if n.t == "RENDERDATASOURCE")
        idx_node = next(n for n in rds.walk() if n.t == "INDEXSOURCEDATA")
        fmt = next(n for n in rds.walk() if n.t == "RENDERINDEXSOURCE").s("format")
        idx = np.frombuffer(bytes(idx_node.data), ">u2" if fmt == "ushort" else ">u4")
        for rs in rds.walk():
            if rs.t != "RENDERSTREAM":
                continue
            db_id = rs.s("dataBlock")[1:]
            db = next(n for n in d.entry[db_id].walk() if n.t == "DATABLOCK" and n.s("id") == db_id)
            st = next((n for n in db.walk() if n.t == "DATABLOCKSTREAM" and n.s("renderType") == "Vertex"
                       and n.s("dataType") == "float3"), None)
            if st is None:
                continue
            raw = bytes(next(n for n in db.walk() if n.t == "DATABLOCKDATA").data)
            n, stride, off = db.u("elementCount"), st.u("stride"), st.u("offset")
            a = np.frombuffer(raw, np.uint8).reshape(n, stride)[:, off:off + 12].copy().view(">f4").reshape(n, 3)
            tris.append(a[idx[: len(idx) // 3 * 3]].reshape(-1, 3, 3).astype(float))
            break
    return np.vstack(tris)


def pieces(name, min_size=1.0):
    for rel in ("route_4/route_objects.pssg", "objects.pssg", "route_0/route_objects.pssg",
                "route_2/route_objects.pssg", "route_6/route_objects.pssg"):
        d = _pssg(rel)
        if f"{name} Root" in d.entry:
            break
    else:
        raise KeyError(name)
    tris = _triangles(d, f"{name} Root")
    v = tris.reshape(-1, 3)
    _, vid = np.unique(np.round(v / 0.05).astype(np.int64), axis=0, return_inverse=True)
    vid = vid.reshape(-1, 3)
    parent = np.arange(vid.max() + 1)

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a
    for a, b, c in vid:
        ra = find(a)
        parent[find(b)] = ra
        parent[find(c)] = ra
    comp = np.array([find(a) for a in vid[:, 0]])
    out = []
    for c in np.unique(comp):
        p = tris[comp == c].reshape(-1, 3)
        lo, hi = p.min(0), p.max(0)
        if max(hi[0] - lo[0], hi[2] - lo[2]) >= min_size:
            out.append([*(lo + hi) / 2, *(hi - lo)])
    return np.array(out)
