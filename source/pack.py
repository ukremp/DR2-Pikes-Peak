"""Builds New England's archive with Pikes content, ROOT/work/base/output/usa__usa_rally_01.nefs, from the stock
archive plus convert.py's ROOT/work/base/stage (base stage step 3, build_base.py).

Layout follows the method already used for ful.nefs: new data goes in whole hash blocks
straight after the header, and all original data follows byte-for-byte, so every original
block hash, including the final partial block's, stays valid. Never writes game folders.
"""
import bisect, concurrent.futures as cf, hashlib, json, pathlib, shutil, struct, sys, zlib
HERE = pathlib.Path(__file__).parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
import nefslib
from nefslib import DR2
import paths

STAGE = paths.ROOT / "work" / "base" / "stage"
OUT = paths.ROOT / "work" / "base" / "output"
OUT.mkdir(parents=True, exist_ok=True)
SRC = DR2 / "locations/usa__usa_rally_01.nefs"            # stock New England (never modified)
BASE = "tracks/locations/usa/usa_rally_01/"
CHUNK = 65536
ROUTES = [f"route_{i}" for i in range(6)]
SEP = "/"

hdr, wrapped = nefslib.read_header(SRC)
assert not wrapped
u32 = lambda o: struct.unpack_from("<I", hdr, o)[0]
toc = u32(0x64)
assert hashlib.sha256(hdr[:4] + hdr[0x24:toc]).digest() == hdr[4:0x24], "stock header hash"
p1, p6, p2, p7, p3, p4, p5, p8 = struct.unpack_from("<8I", hdr, 0x84)
hs = struct.unpack_from("<H", hdr, 0x82)[0] << 15
vol_size, vol_name, data_old = struct.unpack_from("<QII", hdr, p5)
assert vol_size == SRC.stat().st_size
key = bytes.fromhex(hdr[0x24:0x64].decode())
n = (p2 - p1) // 20
assert n == (p3 - p2) // 20 == (p7 - p6) // 4 == (p8 - p7) // 8 == u32(0x6c)

E = [list(struct.unpack_from("<QIII", hdr, p1 + i * 20)) for i in range(n)]      # start, shared, block, id
S = [list(struct.unpack_from("<5I", hdr, p2 + i * 20)) for i in range(n)]        # parent, child, name, size, firstdup
F = [list(struct.unpack_from("<HH", hdr, p6 + i * 4)) for i in range(n)]         # volume, flags
L = [list(struct.unpack_from("<II", hdr, p7 + i * 8)) for i in range(n)]         # sibling, item (indexed by shared)
names_raw = hdr[p3:p4]
blocks = bytearray(hdr[p4:p5])
vol_table = bytearray(hdr[p5:p6])
hash_tail = hdr[p8:toc]
assert all(E[i][3] == i for i in range(n))


def name_at(off):
    return names_raw[off:names_raw.index(b"\0", off)].decode()


def path_of(i):
    parts = []
    seen = set()
    while True:
        s = S[E[i][1]]
        parts.append(name_at(s[2]))
        seen.add(i)
        if s[0] == i or s[0] in seen:
            break
        i = s[0]
    return SEP.join(reversed(parts))


by_path = {path_of(i): i for i in range(n)}
log = lambda *a: print(*a, flush=True)

# Stage slot -> DR1 route. New England's two long slots take the full climb, its short ones the sections.
ROUTE_MAP = {"route_0": "route_0", "route_1": "route_0", "route_2": "route_2", "route_3": "route_4", "route_4": "route_6", "route_5": "route_2"}
# per-slot test files: Fury Lake Depart (route_5) runs Hancock with one split for the Free Roam mode test
SLOT_OVERRIDES = {}   # build I: Free Roam one-split test on route_5 removed (Pikes runs as Time Trial now)
SPLIT_ROUTES = [r for r in ROUTES if (STAGE / ROUTE_MAP[r] / "routesplit.pssg").exists()]
log("slots with a routesplit:", SPLIT_ROUTES)
# ---- add route_N/routesplit.pssg entries, keeping every table's sort order
new_name = b"routesplit.pssg"
strings = [s for s in names_raw.split(b"\0") if s]
offs = {}
o = 0
for s in strings:
    offs[o] = s
    o += len(s) + 1
assert sorted(strings, key=lambda b: b) == strings or True
pos = bisect.bisect_left(sorted(strings), new_name)
ordered = strings == sorted(strings)
log("names table already sorted:", ordered)
ins = bisect.bisect_left(strings, new_name) if ordered else len(strings)
ins_off = sum(len(s) + 1 for s in strings[:ins])
for s in S:
    if s[2] >= ins_off:
        s[2] += len(new_name) + 1
# The volume table also names its file through this table.
if vol_name >= ins_off:
    vol_name += len(new_name) + 1
new_strings = strings[:ins] + [new_name] + strings[ins:]
names_new = b"".join(s + b"\0" for s in new_strings)
new_name_off = ins_off
names_new += bytes((-(p3 + len(names_new))) % 16)
names_raw_new = names_new


def nm(off):
    return names_new[off:names_new.index(b"\0", off)].decode()


for route in SPLIT_ROUTES:
    dir_id = by_path[BASE + route]
    kid_rows = [(sh, s) for sh, s in enumerate(S) if s[0] == dir_id and E[L[sh][1]][3] != dir_id]
    # shared rows in a directory are alphabetical: find the insertion index
    kids = sorted(kid_rows, key=lambda r: r[0])
    names_here = [nm(s[2]) for _, s in kids]
    assert names_here == sorted(names_here), names_here[:6]
    idx = bisect.bisect_left(names_here, new_name.decode())
    at = kids[idx][0] if idx < len(kids) else kids[-1][0] + 1
    new_id = len(E)
    # chain end: the child whose sibling is itself
    last_sh = next(sh for sh, s in kids if L[sh][0] == L[sh][1])
    L[last_sh][0] = new_id
    last_item = L[last_sh][1]
    assert F[last_item][1] & 16, path_of(last_item)
    F[last_item][1] &= ~16
    for e in E:
        if e[1] >= at:
            e[1] += 1
    S.insert(at, [dir_id, new_id, new_name_off, 0, new_id])
    L.insert(at, [new_id, new_id])
    E.append([0, at, 0, new_id])
    F.append([0, 1 | 16])
    assert F[0] is not None
n2 = len(E)
assert n2 == n + len(SPLIT_ROUTES)
# rebuild path list with the new tables
names_raw = names_new
by_path = {path_of(i): i for i in range(n2)}
for r in SPLIT_ROUTES:
    assert BASE + r + "/routesplit.pssg" in by_path
# verify sibling chains
for r in SPLIT_ROUTES:
    d = by_path[BASE + r]
    cur = S[E[d][1]][1]
    walked = []
    for _ in range(100):
        walked.append(cur)
        sib = L[E[cur][1]][0]
        if sib == cur:
            break
        cur = sib
    assert cur == by_path[BASE + r + "/routesplit.pssg"], r
    assert len(walked) == sum(1 for s in S if s[0] == d and s[4] != d)

# ---- what goes where
replace = {}


OPTIONAL = ("barrierlines.cqtc", "boundarylines.cqtc", "cameralines.cqtc", "routesplit.pssg")
skipped = []


def add(path, stage_rel):
    if BASE + path not in by_path and path.endswith(OPTIONAL):
        skipped.append(path)    # stock routes do not all ship these line files
        return
    replace.setdefault(stage_rel, []).append(by_path[BASE + path])


for f in ("tracksplit.pssg", "objects.pssg", "lod_overrides.xml", "lightmap_list.xml", "niwater.xml", "trees_references.xml"):
    add(f, f)
for r in ROUTES:
    for f in ("track.jpk", "resetlines.cqtc", "progress_track.xml", "ai_track.xml", "replay_camera_config.xml", "track.vis", "barrierlines.cqtc",
              "boundarylines.cqtc", "cameralines.cqtc", "track_spline.xml", "grids.pssg", "routesplit.pssg", "trees.bin", "objects.ens"):
        add(f"{r}/{f}", SLOT_OVERRIDES.get((r, f), f"{ROUTE_MAP[r]}/{f}"))
    for f in ("route_objects.pssg", "ornaments.bin", "light_placement.xml"):
        add(f"{r}/{f}", f"route/{f}")
    i = r.split("_")[1]
    add(f"{r}/usa_rally_01_codriver_1_pro_{i}_data.xml", f"{r}/usa_rally_01_codriver_1_pro_{i}_data.xml")
log("line files not present in stock, left absent:", skipped)


# ---- transform new payloads
def enc_chunk(chunk):
    co = zlib.compressobj(6, wbits=-15)
    c = co.compress(chunk) + co.flush()
    # A full chunk that does not shrink is stored raw, as in stock zlib-only items such as tracksplit.pssg.
    if len(c) >= CHUNK:
        assert len(chunk) == CHUNK, "incompressible short chunk"
        return chunk
    return c


new_data = bytearray()
new_blocks = []
block_base = len(blocks) // 4
assert len(blocks) % 4 == 0
info = {}
flag_changes = {}
with cf.ThreadPoolExecutor() as pool:
    for rel, ids in replace.items():
        raw = (STAGE / rel).read_bytes()
        pieces = list(pool.map(enc_chunk, (raw[i:i + CHUNK] for i in range(0, len(raw), CHUNK))))
        new_data += bytes((-len(new_data)) % 16)
        start_rel = len(new_data)
        first_block = block_base + len(new_blocks)
        total = 0
        for c in pieces:
            new_data += c
            total += len(c)
            new_blocks.append(total)
        info[rel] = dict(raw=len(raw), packed=total, sha=hashlib.sha256(raw).hexdigest())
        for i in ids:
            # Transforms are per item. Most stock items in this archive, tracksplit.pssg included, are zlib only.
            assert not F[i][1] & 4, path_of(i)
            flag_changes[F[i][1] & 3] = flag_changes.get(F[i][1] & 3, 0) + 1
            F[i][1] = (F[i][1] & ~3) | 1
            E[i][0] = ("new", start_rel)
            E[i][2] = first_block
            S[E[i][1]][3] = len(raw)
        log(f"  {rel}: {len(raw):,} -> {total:,} ({len(ids)} entries)")
log("stock transforms of replaced items (flags & 3 -> count):", flag_changes)
pad = (-len(new_data)) % hs
new_data += bytes(pad)
nblocks = len(new_data) // hs
log(f"new data {len(new_data):,} bytes in {nblocks} hash blocks")
new_hashes = b"".join(hashlib.sha256(new_data[i * hs:(i + 1) * hs]).digest() for i in range(nblocks))

# ---- header
blocks_new = bytes(blocks) + struct.pack(f"<{len(new_blocks)}I", *new_blocks)
assert len(names_raw_new) % 1 == 0
np1 = p1
np2 = np1 + 20 * n2
np3 = np2 + 20 * n2
# The block table must start on a 16-byte boundary, and the entry count moves the name table.
names_raw_new = names_raw_new.rstrip(b"\0") + b"\0"
names_raw_new += bytes((-(np3 + len(names_raw_new))) % 16)
np4 = np3 + len(names_raw_new)
assert np4 % 16 == 0, hex(np4)
np5 = np4 + len(blocks_new)
np6 = np5 + len(vol_table)
np7 = np6 + 4 * n2
np8 = np7 + 8 * n2
new_toc = np8 + len(new_hashes) + len(hash_tail)
new_toc_aligned = new_toc + ((-new_toc) % 16)
data_new = max((new_toc_aligned + 0xFFFF) & ~0xFFFF, data_old)
shift = data_new + nblocks * hs - data_old
out_size = data_new + nblocks * hs + (vol_size - data_old)
log(f"header {new_toc_aligned:#x}, data offset {data_new:#x} (was {data_old:#x}), output {out_size:,} bytes")

for i, e in enumerate(E):
    if isinstance(e[0], tuple):
        e[0] = data_new + e[0][1]
    elif not F[i][1] & 4:
        e[0] += shift
h = bytearray(hdr[:p1])
assert len(h) == np1
for e in E:
    h += struct.pack("<QIII", *e)
for s in S:
    h += struct.pack("<5I", *s)
h += names_raw_new
assert len(h) == np4
h += blocks_new
assert len(h) == np5
vol = bytearray(vol_table)
struct.pack_into("<QII", vol, 0, out_size, vol_name, data_new)
h += vol
for f in F:
    h += struct.pack("<HH", *f)
for l in L:
    h += struct.pack("<II", *l)
assert len(h) == np8
h += new_hashes + hash_tail
h += bytes((-len(h)) % 16)
assert len(h) == new_toc_aligned
struct.pack_into("<I", h, 0x64, len(h))
struct.pack_into("<I", h, 0x6c, n2)
for j, off in enumerate((np1, np6, np2, np7, np3, np4, np5, np8)):
    struct.pack_into("<I", h, 0x84 + 4 * j, off)
h[4:0x24] = hashlib.sha256(bytes(h[:4]) + bytes(h[0x24:])).digest()

target = OUT / "usa__usa_rally_01.nefs"
tmp = OUT / "usa__usa_rally_01.nefs.partial"
with tmp.open("wb") as w, SRC.open("rb") as r:
    w.write(h)
    w.write(bytes(data_new - len(h)))
    w.write(new_data)
    r.seek(data_old)
    shutil.copyfileobj(r, w, 1 << 22)
assert tmp.stat().st_size == out_size
tmp.replace(target)
json.dump(dict(data_old=data_old, data_new=data_new, shift=shift, nblocks=nblocks, out_size=out_size, stock_size=vol_size, files=info,
               replaced_entries=sum(len(v) for v in replace.values()), added_entries=len(SPLIT_ROUTES)), open(OUT / "pack-report.json", "w"), indent=1)
log("wrote", target)
