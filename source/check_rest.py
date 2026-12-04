"""Checks the widened REST section of route_2 against DR1's and the plan."""
import struct, random, sys
import numpy as np
import convert, cqtc, widen
random.seed(7)
ok = True
def check(c, m):
    global ok
    print("PASS" if c else "FAIL", m); ok &= bool(c)
def rest_of(b, stride):
    ver, cnt = struct.unpack_from("<II", b, 0)
    for i in range(cnt):
        off, size = struct.unpack_from("<QQ", b, 8 + stride * i)
        if b[8 + stride * i + 16:8 + stride * i + 20] == b"REST":
            return cqtc.decode(b[off:off + size])
new_b = (convert.STAGE / "route_2/resetlines.cqtc").read_bytes()
new = rest_of(new_b, 28)
old = rest_of((convert.PP / "route_2/resetlines.cqtc").read_bytes(), 20)
check(len(new["tris"]) == len(old["tris"]) and [t[:3] for t in new["tris"]] == [t[:3] for t in old["tris"]] or
      [tuple(sorted(t[:3])) for t in new["tris"]] == [tuple(sorted(t[:3])) for t in old["tris"]], "same triangles and vertex indices as DR1")
check(np.allclose(new["verts"][:, 1], old["verts"][:, 1], atol=0.05), "heights unchanged (walls only move sideways)")
P = widen.plan("route_2")
lo, io = P["lateral"](old["verts"]); ln, inn = P["lateral"](new["verts"])
check(bool(np.all(np.sign(lo) == np.sign(ln))), "every vertex stays on its side of the road")
inward = np.abs(lo) - np.abs(ln)
check(float(inward.max()) < 0.5, f"no vertex moved toward the road by more than 0.5 m (worst {inward.max():.2f} m, {int((inward > 0.05).sum())} vertices over 5 cm)")
miss = 0
for _ in range(4000):
    t = random.randrange(len(new["tris"])); a, b, c, _m = new["tris"][t]
    w = np.random.dirichlet([1, 1, 1]); p = w @ new["verts"][[a, b, c]]
    miss += t not in cqtc.leaf_tris(new, p[0], p[2])
check(miss == 0, f"rebuilt quadtree finds every triangle ({miss} misses in 4000 samples)")
# other sections byte-identical to the DR1 conversion
def secs(b, stride):
    ver, cnt = struct.unpack_from("<II", b, 0)
    return {b[8 + stride * i + 16:8 + stride * i + 20]: b[struct.unpack_from("<Q", b, 8 + stride * i)[0]:][:struct.unpack_from("<Q", b, 8 + stride * i + 8)[0]] for i in range(cnt)}
o, n = secs((convert.PP / "route_2/resetlines.cqtc").read_bytes(), 20), secs(new_b, 28)
check(all(o[k] == n[k] for k in n if k != b"REST") and set(o) - set(convert.DROP_RESETS) == set(n), "other sections untouched (CRES dropped)")
for side, sel_o, sel_n in (("left", lo > 0, ln > 0), ("right", lo < 0, ln < 0)):
    print(f"  {side}: DR1 p10/p50/p90 {np.percentile(np.abs(lo[sel_o]), [10, 50, 90]).round(1)} -> {np.percentile(np.abs(ln[sel_n]), [10, 50, 90]).round(1)} m")
print("REST CHECKS PASSED" if ok else "REST CHECKS FAILED")
sys.exit(0 if ok else 1)
