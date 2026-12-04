"""Independently re-reads the built archive and compares it with the stage files and the stock archive."""
import hashlib, json, pathlib, struct, sys
HERE = pathlib.Path(__file__).parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import nefslib
from nefslib import DR2
import paths
OUT = paths.ROOT / "work" / "base" / "output"          # pack.py's output (build_base.py --keep-work keeps it)
STAGE = paths.ROOT / "work" / "base" / "stage"
new_p = OUT / "usa__usa_rally_01.nefs"
old_p = DR2 / "locations/usa__usa_rally_01.nefs"
BASE = "tracks/locations/usa/usa_rally_01/"
rep = json.load(open(OUT / "pack-report.json"))
fails = []
def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg, flush=True)
    if not ok:
        fails.append(msg)
hdr, _ = nefslib.read_header(new_p)
toc = struct.unpack_from("<I", hdr, 0x64)[0]
check(hashlib.sha256(hdr[:4] + hdr[0x24:toc]).digest() == hdr[4:0x24], "header hash valid")
A = nefslib.open_archive(new_p)
O = nefslib.open_archive(old_p)
newinv = A.inventory()
oldinv = O.inventory()
np_ = {i["path"]: i for i in newinv}
op = {i["path"]: i for i in oldinv}
check(A.volumes == ["usa__usa_rally_01.nefs"], f"volume table names the archive: {A.volumes}")
check(O.volumes == A.volumes, "volume name matches stock")


def merge_rules(ar, label):
    """Applies the structural rules of FUN_14087f040 and FUN_14087e7f0 to one archive."""
    h = ar.b
    p1, p6, p2, p7, p3, p4, p5, p8 = struct.unpack_from("<8I", h, 0x84)
    n = struct.unpack_from("<I", h, 0x6c)[0]
    E = lambda i: struct.unpack_from("<QIII", h, p1 + i * 20)
    S = lambda s: struct.unpack_from("<5I", h, p2 + s * 20)
    fl = lambda i: struct.unpack_from("<HH", h, p6 + i * 4)[1]
    Sib = lambda s: struct.unpack_from("<II", h, p7 + s * 8)
    name = lambda off: h[p3 + off:h.index(b"\0", p3 + off)].decode()
    problems = []
    for i in range(n):
        e = E(i)
        s = S(e[1])
        if e[3] != s[4] and fl(s[4]) == 0:
            problems.append(f"{i}: dup chain")
        cur, hops = s[4], 0
        while True:
            nxt = E(cur)[3]
            if nxt == cur:
                break
            cur = nxt
            hops += 1
            if hops > n:
                problems.append(f"{i}: dup chain loops")
                break
        if Sib(e[1])[1] != i:
            problems.append(f"{i}: item link {Sib(e[1])[1]}")
        if not (0 <= s[2] < p4 - p3):
            problems.append(f"{i}: name offset")
    # walk every directory from the roots, in sibling order
    def walk(first, parent):
        cur, seen, count, last_seen = first, set(), 0, False
        while True:
            if cur in seen:
                problems.append(f"{parent}: sibling loop")
                return
            seen.add(cur)
            s = E(cur)[1]
            row = S(s)
            f = fl(cur)
            if last_seen:
                problems.append(f"{parent}: entry after last-sibling flag at {name(row[2])}")
            if f & 16:
                last_seen = True
            if f & 4:
                if row[1] == row[4]:
                    problems.append(f"{name(row[2])}: empty directory")
                else:
                    walk(row[1], name(row[2]))
            elif row[1] != cur and row[1] != row[4]:
                problems.append(f"{name(row[2])}: file child field {row[1]} id {cur}")
            sib = Sib(s)[0]
            if sib == cur:
                if not f & 16:
                    problems.append(f"{parent}: chain ends at {name(row[2])} without the flag")
                break
            cur = sib
    roots = [i for i in range(n) if S(E(i)[1])[0] == i]
    first_root = min(roots)
    walk(first_root, "<root>")
    # shared rows stay sorted inside each directory
    by_parent = {}
    for s in range(n):
        by_parent.setdefault(S(s)[0], []).append(name(S(s)[2]))
    unsorted_dirs = [k for k, v in by_parent.items() if v != sorted(v)]
    check(not problems, f"{label}: merge rules hold over {n} entries {problems[:6]}")
    print(f"     {label}: {len(unsorted_dirs)} directories out of name order; roots {len(roots)}")


merge_rules(O, "stock control")
merge_rules(A, "test build")
added = rep["added_entries"]
check(len(newinv) == len(oldinv) + added, f"entries {len(oldinv)} + {added} = {len(newinv)}")
check(set(op) <= set(np_), "all stock paths still present")
new_paths = sorted(set(np_) - set(op))
check(len(new_paths) == added and all(p.endswith("/routesplit.pssg") for p in new_paths), f"only routesplit entries are new: {[p.split('/')[-2] for p in new_paths]}")
# file sizes and hashes through a normal read
m = {"tracksplit.pssg": "tracksplit.pssg", "objects.pssg": "objects.pssg", "lod_overrides.xml": "lod_overrides.xml", "lightmap_list.xml": "lightmap_list.xml", "niwater.xml": "niwater.xml", "trees_references.xml": "trees_references.xml"}
for r in range(6):
    rm = {0: "route_0", 1: "route_0", 2: "route_2", 3: "route_4", 4: "route_6", 5: "route_2"}[r]
    for f in ("track.jpk", "resetlines.cqtc", "progress_track.xml", "ai_track.xml", "replay_camera_config.xml", "track.vis", "barrierlines.cqtc", "boundarylines.cqtc", "cameralines.cqtc", "track_spline.xml", "grids.pssg", "routesplit.pssg", "trees.bin", "objects.ens"):
        m[f"route_{r}/{f}"] = f"{rm}/{f}"   # build I: no per-slot overrides
    for f in ("route_objects.pssg", "ornaments.bin", "light_placement.xml"):
        m[f"route_{r}/{f}"] = f"route/{f}"
    m[f"route_{r}/usa_rally_01_codriver_1_pro_{r}_data.xml"] = f"route_{r}/usa_rally_01_codriver_1_pro_{r}_data.xml"
ok = True
seen = {}
for path in [p for p in m if BASE + p not in np_]:
    print("     absent in stock, skipped:", path)
    del m[path]
for path, rel in m.items():
    it = np_[BASE + path]
    if rel in seen and seen[rel] == (it["start"], it["block"], it["size"]):
        continue
    got = nefslib.extract(A, it)
    want = (STAGE / rel).read_bytes()
    if got != want:
        ok = False
        print("   mismatch", path, len(got), len(want))
    seen[rel] = (it["start"], it["block"], it["size"])
check(ok, f"all {len(m)} replaced entries read back byte-identical ({len(seen)} distinct payloads)")
# stock entries untouched
changed = {BASE + k for k in m}
same = bad = 0
for p, it in op.items():
    if it["flags"] & 4 or p in changed or p not in np_:
        continue
    jt = np_[p]
    if (it["flags"] & ~16) != (jt["flags"] & ~16) or it["size"] != jt["size"] or it["block"] != jt["block"] or it["start"] + rep["shift"] != jt["start"]:
        bad += 1
        print("   moved", p, it, jt)
        continue
    same += 1
check(bad == 0, f"{same} untouched entries keep size, block index and shifted position")
# sample real payloads
for p in (BASE + "patchup_ot.pssg", BASE + "lighting_midday_dry_00.xml", BASE + "route_2/route_patchup_ot.pssg", BASE + "trees.pssg", BASE + "banks/d_amb_usa_rally_01.bnk"):
    if p in op:
        a = nefslib.extract(O, op[p])
        b = nefslib.extract(A, np_[p])
        check(a == b, f"stock payload identical: {p[len(BASE):]} ({len(a):,} bytes)")
# all original data bytes preserved after the new blocks
p1, p6, p2, p7, p3, p4, p5, p8 = struct.unpack_from("<8I", hdr, 0x84)
size, _, data = struct.unpack_from("<QII", hdr, p5)
check(size == new_p.stat().st_size, "volume size matches file")
hs = struct.unpack_from("<H", hdr, 0x82)[0] << 15
h_old = hashlib.sha256()
h_new = hashlib.sha256()
with new_p.open("rb") as f, old_p.open("rb") as g:
    f.seek(data + rep["nblocks"] * hs)
    g.seek(rep["data_old"])
    while True:
        a, b = f.read(1 << 22), g.read(1 << 22)
        if not a and not b:
            break
        h_new.update(a)
        h_old.update(b)
check(h_new.digest() == h_old.digest(), "all original data bytes preserved after the new blocks")
# block hashes
with new_p.open("rb") as f:
    f.seek(data)
    full = (size - data) // hs
    good = 0
    for i in range(full):
        if hashlib.sha256(f.read(hs)).digest() == hdr[p8 + i * 32:p8 + (i + 1) * 32]:
            good += 1
check(good == full, f"{good}/{full} complete data-block hashes valid")
with old_p.open("rb") as g:
    oh, _ = nefslib.read_header(old_p)
    oldp8 = struct.unpack_from("<8I", oh, 0x84)[7]
    oldtoc = struct.unpack_from("<I", oh, 0x64)[0]
check(hdr[p8 + rep["nblocks"] * 32:p8 + rep["nblocks"] * 32 + oldtoc - oldp8] == oh[oldp8:oldtoc], "stock hash table carried over unchanged, including the final partial block")
print("FAILURES:" if fails else "ALL ARCHIVE CHECKS PASSED", fails)
print("sha256", hashlib.sha256(new_p.read_bytes()).hexdigest() if new_p.stat().st_size < 1 << 33 else "skipped", "size", new_p.stat().st_size)
sys.exit(1 if fails else 0)
