"""Independent checks of the converted tree files against DR1 placements and DR2 stock layout."""
import pathlib, struct, re, collections, sys
import convert
F = convert.TREE_REC
refs_new = (convert.STAGE / "trees_references.xml").read_bytes()
maxi = {int(a): int(b) for a, b in re.findall(rb'reference_id="(\d+)"[^>]*?max_instances="(\d+)"', refs_new)}
ok = True
def check(c, msg):
    global ok
    print("PASS" if c else "FAIL", msg); ok &= bool(c)
stock = convert.H("route_0/trees.bin")
for rt in convert.DR1_ROUTES:
    b = (convert.STAGE / rt / "trees.bin").read_bytes()
    n, z, flagged, ptr = struct.unpack_from("<IIII", b, 48)
    check(b[:48] == stock[:36] + b[36:40] + stock[40:48] and ptr == 72 and struct.unpack_from("<II", b, 64) == (0, n), f"{rt} header layout matches stock")
    if n == 0:
        check(len(b) == 168, f"{rt} empty file, 168 bytes")
        continue
    check(len(b) == 72 + 96 * n, f"{rt} size = 72 + 96 x {n}")
    R = [F.unpack_from(b, 72 + 96 * k) for k in range(n)]
    check([r[0] for r in R] == sorted(r[0] for r in R), f"{rt} sorted by reference id")
    vis = struct.unpack_from("<16I", (convert.STAGE / rt / "track.vis").read_bytes(), 0x40)[3]
    check(sorted(r[1] for r in R) == list(range(n)) and n == vis and len({r[18] for r in R}) == n, f"{rt} visibility indices 0..{n-1} match track.vis tree count {vis}; ids unique")
    check(flagged == 0 and all(r[16] == 0 and r[20] == 0 for r in R), f"{rt} all trees flag 0 (visibility-indexed), header count {flagged}")
    c = collections.Counter(r[0] for r in R)
    check(all(maxi.get(i, 0) >= cnt for i, cnt in c.items()), f"{rt} every model within max_instances")
    types, inst = convert._read_dr1_trees((convert.PP / rt / "trees.bin").read_bytes())
    byk = {r[1]: r for r in R}
    exact = all(abs(byk[k][11] - d[11]) < 1e-3 and abs(byk[k][13] - d[13]) < 1e-3 and (abs(byk[k][12] - d[12]) < 1e-3 if "dist" not in types[d[0]][0] else byk[k][12] == -90.0) for k, d in enumerate(inst))
    check(exact, f"{rt} each DR1 instance k sits at its own DR1 position (distant tiles hidden at y -90)")
    R = [r for r in R if r[12] != -90.0]
    if not R:
        print("     no visible trees on", rt)
        continue
    # collision entities: each one twins a visible tree (same model, transform, tag = unique id)
    ens = (convert.STAGE / rt / "objects.ens").read_text(encoding="utf8")
    E = re.findall(r'<TEMPLATEBASICENTITYINSTANCE id="([^"]+)" uri="route_objecttypes.pssg#([^"]+)" instance_tag="(\d+)" layer_mask="0">\s*<TEMPLATETRANSFORM>([^<]+)</TEMPLATETRANSFORM>', ens)
    names = {int(a): b.decode() for a, b in re.findall(rb'reference_id="(\d+)" filename="([^"]+)"', refs_new)}
    by_id = {r[18]: r for r in R}
    bad = 0
    for eid, typ, tag, tr in E:
        r = by_id.get(int(tag)); v = [float(x) for x in tr.split()]
        if r is None or names[r[0]] != typ or len(v) != 16 or max(abs(a - b) for a, b in zip(v[0:3] + v[4:7] + v[8:11] + v[12:15], list(r[2:11]) + list(r[11:14]))) > 1e-3 or v[3] or v[7] or v[11] or v[15] != 1:
            bad += 1
    check(len(E) == ens.count("<TEMPLATEBASICENTITYINSTANCE") and len({e[0] for e in E}) == len(E) and len({e[2] for e in E}) == len(E) and bad == 0,
          f"{rt} {len(E):,} collision entities, each twins its tree (model, transform, tag), ids unique")
    otypes = convert.H("route_2/route_objecttypes.pssg")
    check(all(t.encode() in otypes for t in {e[1] for e in E}), f"{rt} every entity type exists in route_objecttypes.pssg")
    sc = [(r[5] ** 2 + r[6] ** 2 + r[7] ** 2) ** .5 for r in R]
    check(0.29 <= min(sc) and max(sc) <= 2.01, f"{rt} scales {min(sc):.2f}-{max(sc):.2f} within 0.3-2.0")
    nan = [x for r in R for x in r[2:14] if x != x]
    check(not nan, f"{rt} no NaN in matrices or positions")
    lo = [min(r[11] for r in R), min(r[13] for r in R)]; hi = [max(r[11] for r in R), max(r[13] for r in R)]
    check(-7850 <= lo[0] and hi[0] <= 7850 and -7850 <= lo[1] and hi[1] <= 7850, f"{rt} inside header bounds x {lo[0]:.0f}..{hi[0]:.0f} z {lo[1]:.0f}..{hi[1]:.0f}")
old = convert.H("trees_references.xml")
check(re.sub(rb'max_instances="\d+"', b"", old) == re.sub(rb'max_instances="\d+"', b"", refs_new), "trees_references.xml: only max_instances values changed")
print("ALL TREE CHECKS PASSED" if ok else "TREE CHECKS FAILED")
sys.exit(0 if ok else 1)
