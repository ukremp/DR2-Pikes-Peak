"""Iterative read-only pssg parser; keeps node metadata, never payload."""
import struct

U = struct.Struct(">I")
H3 = struct.Struct(">III")
H2 = struct.Struct(">II")


class Pssg:
    def __init__(self, b):
        self.b = b
        assert b[:4] == b"PSSG"
        self.types, self.attrs = {}, {}
        pos = 16
        def s():
            nonlocal pos
            n = U.unpack_from(b, pos)[0]
            pos += 4
            t = b[pos:pos + n].decode("latin1")
            pos += n
            return t
        for _ in range(U.unpack_from(b, 12)[0]):
            i = U.unpack_from(b, pos)[0]
            pos += 4
            self.types[i] = s()
            c = U.unpack_from(b, pos)[0]
            pos += 4
            for _ in range(c):
                a = U.unpack_from(b, pos)[0]
                pos += 4
                self.attrs[a] = s()
        self.nodes = []
        self.limit = len(b)
        self.root = self._walk(pos)

    def _attr(self, v):
        n = len(v)
        if n == 4:
            return U.unpack_from(v, 0)[0]
        if n >= 4 and U.unpack_from(v, 0)[0] == n - 4:
            try:
                return v[4:].decode("utf8")
            except UnicodeDecodeError:
                return v.hex()
        if n == 4:
            return U.unpack_from(v, 0)[0]
        return v.hex() if n <= 64 else f"<{n} bytes>"

    def _children_ok(self, pos, end):
        b, types = self.b, self.types
        if pos >= end:
            return False
        while pos < end:
            if pos + 12 > end:
                return False
            cid, cs, cas = H3.unpack_from(b, pos)
            if cid not in types or cs < 4 or cas > cs - 4 or pos + 8 + cs > end:
                return False
            pos += 8 + cs
        return pos == end

    def _walk(self, start):
        b = self.b
        root_idx = None
        stack = [(start, None, self.limit)]
        # depth-first; siblings pushed in reverse
        while stack:
            pos, parent, limit = stack.pop()
            kind, size, asz = H3.unpack_from(b, pos)
            end = pos + 8 + size
            ae = pos + 12 + asz
            p = pos + 12
            attrs = {}
            while p < ae:
                aid, l = H2.unpack_from(b, p)
                p += 8
                attrs[self.attrs.get(aid, aid)] = self._attr(b[p:p + l])
                p += l
            idx = len(self.nodes)
            n = {"t": self.types[kind], "a": attrs, "p": parent, "off": ae, "end": end, "kids": []}
            self.nodes.append(n)
            if parent is not None:
                self.nodes[parent]["kids"].append(idx)
            else:
                root_idx = idx
            if self._children_ok(ae, end):
                q = ae
                kids = []
                while q < end:
                    _, cs, _ = H3.unpack_from(b, q)
                    kids.append(q)
                    q += 8 + cs
                for q in reversed(kids):
                    stack.append((q, idx, end))
        return root_idx

    def of_type(self, t):
        return [n for n in self.nodes if n["t"] == t]
