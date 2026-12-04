"""Read-only reader for plain-header nefs 2.0 archives (DR2 location archives and the ones built here).
Handles raw items (block 0xffffffff), AES (flag 2), zlib (flag 1) and full 64 KB blocks stored raw."""
import pathlib, struct, zlib
import paths
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

CHUNK = 0x10000
EXE = paths.DR2 / "dirtrally2.exe"
RSA_N_AT = 18817416                       # 128-byte little-endian RSA modulus in the exe (file offset)


def unwrap_intro(first):
    """Wrapped NeFS header: the first 0x80 bytes are RSA-signed (e = 65537, modulus in the exe). The result is
    the plain intro (little-endian, 126 bytes kept, last 2 zero); the rest of the header is AES-ECB with the key
    the intro holds as a hex string at +0x24."""
    with EXE.open("rb") as f:
        f.seek(RSA_N_AT)
        n = int.from_bytes(f.read(128), "little")
    m = pow(int.from_bytes(first[:0x80], "little"), 65537, n).to_bytes(128, "little")
    intro = m[:126] + b"\0\0"
    assert intro[:4] == b"NeFS", "header unwrap failed"
    return intro


class Archive:
    def __init__(self, path):
        self.path = pathlib.Path(path)
        with self.path.open("rb") as f:
            first = f.read(0x80); f.seek(0)
            if first[:4] != b"NeFS":
                first = unwrap_intro(first)          # wrapped header (Scotland, Wales, Greece, Finland, ...)
                size = struct.unpack_from("<I", first, 0x64)[0]
                f.seek(0x80)
                rest = f.read(size - 0x80)
                key = bytes.fromhex(first[0x24:0x64].decode())
                d = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
                n16 = len(rest) // 16 * 16
                self.h = first + d.update(rest[:n16]) + d.finalize() + rest[n16:]
            else:
                self.h = f.read(struct.unpack_from("<I", first, 0x64)[0])
        h = self.h
        assert h[:4] == b"NeFS" and struct.unpack_from("<I", h, 0x68)[0] == 0x20000
        self.p1, self.p6, self.p2, self.p7, self.p3, self.p4, self.p5, self.p8 = struct.unpack_from("<8I", h, 0x84)
        self.n = struct.unpack_from("<I", h, 0x6c)[0]
        self.key = bytes.fromhex(h[0x24:0x64].decode())
        self.E = [struct.unpack_from("<QIII", h, self.p1 + 20 * i) for i in range(self.n)]
        self.S = [struct.unpack_from("<5I", h, self.p2 + 20 * i) for i in range((self.p3 - self.p2) // 20)]
        self.F = [struct.unpack_from("<HH", h, self.p6 + 4 * i) for i in range(self.n)]
        self.names = h[self.p3:self.p4]

    def name(self, off):
        return self.names[off:self.names.index(b"\0", off)].decode()

    def path_of(self, i):
        parts, seen = [], set()
        while i not in seen:
            seen.add(i); s = self.S[self.E[i][1]]; parts.append(self.name(s[2]))
            if s[0] == i: break
            i = s[0]
        return "/".join(reversed(parts))

    def items(self):
        for i, (start, sh, block, ident) in enumerate(self.E):
            yield dict(id=i, path=self.path_of(i), start=start, size=self.S[sh][3], block=block,
                       flags=self.F[i][1], is_dir=bool(self.F[i][1] & 4))

    def read(self, it, f=None):
        own = f is None
        f = f or self.path.open("rb")
        try:
            f.seek(it["start"])
            if it["block"] == 0xffffffff:
                return f.read(it["size"])
            out, prev = bytearray(), 0
            for k in range((it["size"] + CHUNK - 1) // CHUNK):
                end = struct.unpack_from("<I", self.h, self.p4 + 4 * (it["block"] + k))[0]
                blk = f.read(end - prev); prev = end
                if it["flags"] & 2:
                    d = Cipher(algorithms.AES(self.key), modes.ECB()).decryptor()
                    n16 = len(blk) // 16 * 16
                    blk = d.update(blk[:n16]) + d.finalize() + blk[n16:]
                want = min(CHUNK, it["size"] - len(out))
                if it["flags"] & 1 and not (len(blk) == CHUNK and want == CHUNK):
                    blk = zlib.decompress(blk, -15)
                out += blk[:want]
            assert len(out) == it["size"], (it["path"], len(out), it["size"])
            return bytes(out)
        finally:
            if own: f.close()
