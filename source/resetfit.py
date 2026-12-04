"""Fits converted reset lines into the fixed chunk capacities of game_2_1.dat.
Writes only under ./resetpatch; never touches the game.

The executable holds this archive's header, so each 64 KB chunk must keep its compressed length.
A section stores offsets to its arrays, so arrays can move and zero gaps can separate them, which
lets each chunk stay under its capacity. Vertex precision is reduced only as far as needed."""
import hashlib, json, pathlib, struct, sys, zlib
HERE = pathlib.Path(__file__).parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import nefslib
from nefslib import DR2, Archive
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
OUT = HERE / "resetpatch"
OUT.mkdir(exist_ok=True)
STOCK_RANGES = json.loads((HERE / "stock_ranges.json").read_text())
STAGE = HERE / "stage"
ROUTE_MAP = {"route_0": "route_0", "route_1": "route_0", "route_2": "route_2", "route_3": "route_4", "route_4": "route_6", "route_5": "route_2"}
BASE = "tracks/locations/usa/usa_rally_01/%s/resetlines.cqtc"
CHUNK = 65536
# REST is the wall that matters. Lower entries are dropped first if everything cannot fit.
PRIORITY = [b"REST", b"DRES", b"SCRS", b"TDRS", b"ACRS", b"TRES", b"CRES"]
QUANT = [(0, 0, 0), (4, 2, 4), (6, 3, 6), (8, 4, 8), (10, 5, 10)]

exe = (DR2 / "dirtrally2.exe").read_bytes()
assert hashlib.sha256(exe).hexdigest() == "c119f509fc315d8168aa7aaa5d0a1ee8e3570c7220bd6cbb2d337d6725d73442"
a = Archive(exe, 17766008, 22504320)
inv = {i["path"]: i for i in a.inventory()}
assert a.volumes == ["game_2_1.dat"], a.volumes
dat = DR2 / "game" / "game_2_1.dat"


def deflate(raw):
    c = zlib.compressobj(9, wbits=-15)
    return c.compress(raw) + c.flush()


def aes(data, enc):
    n = len(data) & ~15
    c = Cipher(algorithms.AES(a.key), modes.ECB())
    op = c.encryptor() if enc else c.decryptor()
    return op.update(data[:n]) + op.finalize() + data[n:]


def unpack_chunk(blk, raw_len, flags):
    if flags & 2:
        blk = aes(blk, False)
    if flags & 1 and len(blk) < CHUNK:
        return zlib.decompressobj(-15).decompress(blk)[:raw_len]
    return blk[:raw_len]


def parse_container(b):
    ver, cnt = struct.unpack_from("<II", b, 0)
    assert ver == 3
    out = []
    for i in range(cnt):
        off, size = struct.unpack_from("<QQ", b, 8 + i * 28)
        out.append((b[8 + i * 28 + 16:8 + i * 28 + 20], struct.unpack_from("<Q", b, 8 + i * 28 + 20)[0], b[off:off + size]))
    return out


def split_section(s):
    tris, verts, mats, v_off, tree_off, tri_off, extra_off = struct.unpack_from("<7i", s, 0x18)
    assert mats >= 1 and v_off == 0x34 + 4 * mats and tree_off == v_off + verts * 8
    assert extra_off == tri_off + tris * 7 and tree_off <= tri_off <= len(s)
    return dict(head=s[:v_off], verts=s[v_off:tree_off], tree=s[tree_off:tri_off], tris=s[tri_off:extra_off], extra=s[extra_off:], nv=verts, nt=tris)


def quantize(v, q):
    """Clears low bits of the big-endian x24, y16, z24 vertices, rounding to nearest."""
    if q == (0, 0, 0):
        return v
    qx, qy, qz = q
    out = bytearray(v)
    for i in range(0, len(v), 8):
        x = int.from_bytes(v[i:i + 3], "big")
        y = int.from_bytes(v[i + 3:i + 5], "big")
        z = int.from_bytes(v[i + 5:i + 8], "big")
        x = min((x + (1 << qx >> 1)) >> qx << qx, 0xFFFFFF)
        y = min((y + (1 << qy >> 1)) >> qy << qy, 0xFFFF)
        z = min((z + (1 << qz >> 1)) >> qz << qz, 0xFFFFFF)
        out[i:i + 3] = x.to_bytes(3, "big")
        out[i + 3:i + 5] = y.to_bytes(2, "big")
        out[i + 5:i + 8] = z.to_bytes(3, "big")
    return bytes(out)


class Layout:
    """Places arrays into a zero image, one array at a time, keeping every touched chunk within capacity."""

    def __init__(self, size, caps):
        self.size, self.caps = size, caps
        self.buf = bytearray(size)
        self.cursor = 0

    def chunk_ok(self, i):
        raw = bytes(self.buf[i * CHUNK:(i + 1) * CHUNK])
        n = len(deflate(raw))
        n += (-n) % 16
        return n <= self.caps[i] and n < CHUNK

    def try_at(self, pos, data):
        if pos + len(data) > self.size:
            return False
        first, last = pos // CHUNK, (pos + len(data) - 1) // CHUNK
        saved = bytes(self.buf[pos:pos + len(data)])
        self.buf[pos:pos + len(data)] = data
        ok = all(self.chunk_ok(i) for i in range(first, last + 1))
        if not ok:
            self.buf[pos:pos + len(data)] = saved
        return ok

    def place(self, data, align=16):
        pos = (self.cursor + align - 1) & ~(align - 1)
        step = 1024
        while pos + len(data) <= self.size:
            if self.try_at(pos, data):
                self.cursor = pos + len(data)
                return pos
            pos = (pos + step + align - 1) & ~(align - 1)
        return None


def build(slot_size, caps, sections, q):
    """Returns (image, kept tags) or None. A section that cannot fit is dropped by raising to the caller."""
    n = len(sections)
    lay = Layout(slot_size, caps)
    lay.cursor = 8 + 28 * n
    table = []
    for tag, mask, s in sections:
        parts = split_section(s)
        verts = quantize(parts["verts"], q)
        head = bytearray(parts["head"])
        section_at = lay.place(bytes(head), 16)
        if section_at is None:
            return None
        rel = {}
        for name, data in (("verts", verts), ("tree", parts["tree"]), ("tris", parts["tris"]), ("extra", parts["extra"])):
            at = lay.place(data, 16) if data else section_at + len(head)
            if at is None:
                return None
            rel[name] = at - section_at
        struct.pack_into("<4i", head, 0x24, rel["verts"], rel["tree"], rel["tris"], rel["extra"])
        lay.buf[section_at:section_at + len(head)] = head
        end = section_at + rel["extra"] + len(parts["extra"])
        table.append((section_at, end - section_at, tag, mask))
    hdr = struct.pack("<II", 3, n) + b"".join(struct.pack("<QQ", o, z) + t + struct.pack("<Q", m) for o, z, t, m in table)
    lay.buf[0:len(hdr)] = hdr
    if not all(lay.chunk_ok(i) for i in range(len(caps))):
        return None
    return bytes(lay.buf), table


def fit(slot_size, caps, sections):
    order = sorted(sections, key=lambda s: PRIORITY.index(s[0]) if s[0] in PRIORITY else len(PRIORITY))
    for keep in range(len(order), 0, -1):
        kept = order[:keep]
        for q in QUANT:
            r = build(slot_size, caps, kept, q)
            if r:
                return r[0], r[1], q, [s[0].decode() for s in order[keep:]]
    return None


def verify(image, original_sections, q):
    """Reads the image the way the game does and checks geometry against the source."""
    by = {}
    for tag, mask, s in original_sections:
        by.setdefault(tag, []).append(s)
    ver, cnt = struct.unpack_from("<II", image, 0)
    assert ver == 3
    worst = 0.0
    for i in range(cnt):
        off, size = struct.unpack_from("<QQ", image, 8 + i * 28)
        tag = image[8 + i * 28 + 16:8 + i * 28 + 20]
        assert off + size <= len(image)
        s = image[off:off + size]
        src = split_section(by[tag].pop(0))
        tris, verts, mats, v_off, tree_off, tri_off, extra_off = struct.unpack_from("<7i", s, 0x18)
        assert (tris, verts) == (src["nt"], src["nv"]) and s[:0x24] == src["head"][:0x24] and s[0x34:0x34 + 4 * mats] == src["head"][0x34:0x34 + 4 * mats]
        assert s[tree_off:tree_off + len(src["tree"])] == src["tree"]
        assert s[tri_off:tri_off + len(src["tris"])] == src["tris"]
        assert s[extra_off:extra_off + len(src["extra"])] == src["extra"]
        bb = struct.unpack_from("<6f", s, 0)
        ex, ey, ez = (bb[3] - bb[0]) / 2**24, (bb[4] - bb[1]) / 2**16, (bb[5] - bb[2]) / 2**24
        got, want = s[v_off:v_off + verts * 8], src["verts"]
        for k in range(0, len(want), 8):
            dx = abs(int.from_bytes(got[k:k + 3], "big") - int.from_bytes(want[k:k + 3], "big")) * ex
            dy = abs(int.from_bytes(got[k + 3:k + 5], "big") - int.from_bytes(want[k + 3:k + 5], "big")) * ey
            dz = abs(int.from_bytes(got[k + 5:k + 8], "big") - int.from_bytes(want[k + 5:k + 8], "big")) * ez
            worst = max(worst, dx, dy, dz)
        for t in range(tris):  # index ranges, same arithmetic as FUN_140dce8a0
            p = tri_off + t * 7
            base = (s[p] << 16) | (s[p + 1] << 8) | s[p + 2]
            v1 = base + s[p + 4] + ((s[p + 3] & 0xF0) << 4)
            v2 = base + s[p + 5] + ((s[p + 3] & 0x0F) << 8)
            assert base < verts and v1 < verts and v2 < verts, (tag, t, base, v1, v2, verts)
    return worst


report = []
for slot, src in ROUTE_MAP.items():
    it = inv[BASE % slot]
    vol, flags = struct.unpack_from("<HH", exe, a.secondary + a.p6 + it["id"] * 4)
    assert flags & 1
    n = (it["size"] + CHUNK - 1) // CHUNK
    ends = [struct.unpack_from("<I", exe, a.base + a.p4 + 4 * (it["block"] + i))[0] for i in range(n)]
    caps = [e - (ends[i - 1] if i else 0) for i, e in enumerate(ends)]
    with dat.open("rb") as f:
        f.seek(it["start"])
        orig = f.read(ends[-1])
    # The stored "original" bytes must be stock, never an earlier patch (build F was first fitted against build E's bytes).
    assert hashlib.sha256(orig).hexdigest() == STOCK_RANGES[slot], f"{slot}: game_2_1.dat range is not stock; run Restore-Stock first"
    stock, prev = bytearray(), 0
    for e in ends:
        stock += unpack_chunk(orig[prev:e], min(CHUNK, it["size"] - len(stock)), flags)
        prev = e
    assert len(stock) == it["size"] and struct.unpack_from("<I", stock, 0)[0] == 3
    sections = parse_container((STAGE / src / "resetlines.cqtc").read_bytes())
    r = fit(it["size"], caps, sections)
    if r is None:
        report.append(dict(slot=slot, dr1=src, fitted=False))
        print(slot, "DOES NOT FIT", flush=True)
        continue
    image, table, q, dropped = r
    worst = verify(image, [s for s in sections if s[0].decode() not in dropped], q)
    out = bytearray()
    for i, cap in enumerate(caps):
        raw = image[i * CHUNK:(i + 1) * CHUNK]
        d = deflate(raw)
        if flags & 2:
            d += bytes((-len(d)) % 16)
        assert len(d) <= cap and cap != CHUNK
        d += bytes(cap - len(d))
        out += aes(d, True) if flags & 2 else d
    assert len(out) == ends[-1]
    check, prev = bytearray(), 0
    for e in ends:
        check += unpack_chunk(bytes(out[prev:e]), min(CHUNK, it["size"] - len(check)), flags)
        prev = e
    assert bytes(check) == image
    (OUT / f"{slot}.new").write_bytes(out)
    (OUT / f"{slot}.orig").write_bytes(orig)
    report.append(dict(slot=slot, dr1=src, fitted=True, start=it["start"], span=ends[-1], flags=flags, size=it["size"],
                       sections=[t[2].decode() for t in table], dropped=dropped, quant_bits=q, worst_error_m=round(worst, 3),
                       sha_new=hashlib.sha256(out).hexdigest(), sha_orig=hashlib.sha256(orig).hexdigest()))
    print({k: v for k, v in report[-1].items() if not k.startswith("sha")}, flush=True)
(OUT / "manifest.json").write_text(json.dumps(dict(archive="game/game_2_1.dat", exe_sha256=hashlib.sha256(exe).hexdigest(), ranges=report), indent=1))
print("done")
