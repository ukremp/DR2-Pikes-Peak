"""Read-only reader for DiRT Rally 1 game.bin (nefs 1.6 header embedded in drt.exe). Never writes game files.

GameBin(dr1) reads the game.bin of the DiRT Rally folder dr1; the module-level items() / extract() read the one
of paths.DR1 (opened on first use)."""
import re, struct, zlib, pathlib, sys
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import paths
u32 = lambda b, o: struct.unpack_from("<I", b, o)[0]
B = 0xbf6420                                # file offset of the game.bin header inside drt.exe


class GameBin:
    def __init__(self, dr1):
        self.dr1 = pathlib.Path(dr1)
        exe = (self.dr1 / "drt.exe").read_bytes()
        h = exe[B:B + u32(exe, B + 0x64)]
        nvol, hbs = struct.unpack_from("<HH", h, 0x80)
        p1, p6, p2, p7, p3, p4, p5, p8 = struct.unpack_from("<8I", h, 0x88)
        self.n = n = u32(h, 0x6c)
        self.E = list(struct.iter_unpack("<QIII", h[p1:p1 + 20 * n]))
        self.S = S = list(struct.iter_unpack("<5I", h[p2:p3]))
        self.names = names = h[p3:p4]
        self.key = bytes.fromhex(h[0x24:0x64].decode())
        self.vols = []
        for i in range(nvol):
            size, name, off = struct.unpack_from("<QII", h, p5 + 16 * i)
            self.vols.append((names[name:names.index(b"\0", name)].decode(), size, off))
        # secondary (writable) tables live elsewhere in the exe: entry table of (volume u16, flags u16) then
        # shared (sibling, first dup)
        probe = b"".join(b".{4}" + re.escape(struct.pack("<I", v[4])) for v in S[:12])
        sec = [m.start() - 4 * n for m in re.finditer(probe, exe, re.S)]
        sec = [s for s in sec if s >= 0 and all(v < nvol and f < 64 for v, f in struct.iter_unpack("<HH", exe[s:s + 4 * n]))]
        assert len(sec) == 1, sec
        self.SEC = sec[0]
        self.FL = list(struct.iter_unpack("<HH", exe[self.SEC:self.SEC + 4 * n]))
        self.blk = h[p4:p5]

    def nm(self, o):
        return self.names[o:self.names.index(b"\0", o)].decode()

    def path(self, i):
        parts, seen = [], set()
        while i not in seen:
            seen.add(i); s = self.S[self.E[i][1]]; parts.append(self.nm(s[2]))
            if s[0] == i: break
            i = s[0]
        return "/".join(reversed(parts))

    def items(self):
        for i, (start, shared, block, ident) in enumerate(self.E):
            yield dict(id=i, path=self.path(i), start=start, size=self.S[shared][3], block=block, flags=self.FL[i][1],
                       vol=self.FL[i][0])

    def extract(self, it, entry_size=None):
        with (self.dr1 / self.vols[it["vol"]][0]).open("rb") as f:
            f.seek(it["start"])
            if it["block"] == 0xffffffff: return f.read(it["size"])
            out, prev = bytearray(), 0
            for k in range((it["size"] + 0x1ffff) // 0x20000):
                end, tr = struct.unpack_from("<IH", self.blk, 8 * (it["block"] + k))[:2]
                data = f.read(end - prev); prev = end
                if tr & 4 or it["flags"] & 2:
                    d = Cipher(algorithms.AES(self.key), modes.ECB()).decryptor(); data = d.update(data[:len(data) // 16 * 16]) + d.finalize() + data[len(data) // 16 * 16:]
                if tr & 1:
                    try: data = zlib.decompress(data, -15)
                    except zlib.error: pass
                out += data[:min(0x20000, it["size"] - len(out))]
            return bytes(out)


_game = None


def _default():
    global _game
    if _game is None:
        _game = GameBin(paths.DR1)
    return _game


def items():
    return _default().items()


def extract(it, entry_size=None):
    return _default().extract(it, entry_size)


if __name__ == "__main__":
    g = _default()
    print("volumes", g.vols, "secondary", hex(g.SEC), "entries", g.n, "block entries", len(g.blk) // 8)
    for it in g.items():
        if any(k in it["path"].lower() for k in sys.argv[1:]): print(it)
