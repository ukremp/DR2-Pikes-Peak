"""Read-only CTPK (DR2 catalogues/base.ctpk) reader: strings, type table, protobuf records."""
import struct, zlib
def u32(b, o): return struct.unpack_from('<I', b, o)[0]

class Ctpk:
    def __init__(self, b):
        self.b = b
        assert b[:4] == b'CTPK'
        cnt = u32(b, 0x18); p = 0x1c; self.S = []
        for k in range(cnt):
            L = u32(b, p); self.S.append(b[p+4:p+4+L].decode('latin1')); p += 4 + L
        self.strings_end = p
        nt = u32(b, p); p += 4
        self.T = [struct.unpack_from('<II', b, p + 8*i) for i in range(nt)]
        self.table_end = p + 8*nt
        offs = sorted(o for _, o in self.T if o != 0xffffffff) + [len(b)]
        self.blocks = {}
        for h, o in self.T:
            if o == 0xffffffff: continue
            self.blocks[h] = (o, offs[offs.index(o) + 1])

    def records(self, th):
        o, end = self.blocks[th]
        b = self.b; n = u32(b, o); p = o + 4; out = []
        for _ in range(n):
            rid, L = struct.unpack_from('<II', b, p); out.append((rid, b[p+8:p+8+L], p)); p += 8 + L
        return out, p, end

def varint(b, p):
    v = s = 0
    while True:
        c = b[p]; p += 1; v |= (c & 0x7f) << s; s += 7
        if not c & 0x80: return v, p

def fields(m):
    p = 0; out = []
    while p < len(m):
        k, p = varint(m, p); f, w = k >> 3, k & 7
        if w == 0: v, p = varint(m, p)
        elif w == 1: v = struct.unpack_from('<Q', m, p)[0]; p += 8
        elif w == 5: v = struct.unpack_from('<I', m, p)[0]; p += 4
        elif w == 2: L, p = varint(m, p); v = m[p:p+L]; p += L
        else: raise ValueError(w)
        out.append((f, w, v))
    return out

def djb2(s, seed=5381):
    h = seed
    for c in s.encode(): h = (h * 33 + c) & 0xffffffff
    return h
def fnv1a(s):
    h = 0x811c9dc5
    for c in s.encode(): h = ((h ^ c) * 0x01000193) & 0xffffffff
    return h
def crc(s): return zlib.crc32(s.encode()) & 0xffffffff
