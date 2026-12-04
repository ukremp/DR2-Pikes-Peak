"""Validates the cqtc reader against DR1 and stock files, then round-trips through the writer."""
import struct, random, pathlib, sys
import numpy as np
import cqtc
random.seed(1)
def sections(b, stride):
    ver, cnt = struct.unpack_from("<II", b, 0)
    for i in range(cnt):
        off, size = struct.unpack_from("<QQ", b, 8 + stride * i)
        yield b[8 + stride * i + 16:8 + stride * i + 20].decode(), b[off:off + size]
def coverage(sec, n=3000):
    """every triangle whose x/z bounds hold the sample point must be in the leaf the tree returns"""
    V = sec["verts"]; miss = 0; checked = 0
    for _ in range(n):
        t = random.randrange(len(sec["tris"]))
        a, b, c, _m = sec["tris"][t]
        w = np.random.dirichlet([1, 1, 1])
        p = w @ V[[a, b, c]]
        got = cqtc.leaf_tris(sec, p[0], p[2])
        checked += 1
        if t not in got:
            miss += 1
    return checked, miss
ok = True
import convert
srcs = [("DR1 route_2", (convert.PP / "route_2/resetlines.cqtc").read_bytes(), 20),
        ("stock route_2", convert.H("route_2/resetlines.cqtc"), 28)]
for label, b, stride in srcs:
    for tag, s in sections(b, stride):
        sec = cqtc.decode(s)
        checked, miss = coverage(sec)
        print(f"{label} {tag}: tris {len(sec['tris'])} stored-tree misses {miss}/{checked}")
        ok &= miss == 0
        # writer round trip with same geometry
        out = cqtc.encode(None, sec["verts"], sec["tris"], sec["mats"])
        sec2 = cqtc.decode(out)
        err = np.abs(sec2["verts"] - sec["verts"]).max()
        same_tris = [tuple(sorted(t[:3])) for t in sec2["tris"]] == [tuple(sorted(t[:3])) for t in sec["tris"]]
        checked2, miss2 = coverage(sec2)
        print(f"     rebuilt: {len(out):,} bytes (was {len(s):,}), vertex error {err*100:.2f} cm, tris same {same_tris}, rebuilt-tree misses {miss2}/{checked2}")
        ok &= miss2 == 0 and same_tris and err < 0.05
print("CQTC OK" if ok else "CQTC FAIL")
