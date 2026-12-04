"""pssg tree that keeps raw attribute bytes, and a writer that targets another file's schema."""
import struct

U = struct.Struct(">I")
H3 = struct.Struct(">III")
H2 = struct.Struct(">II")


class N:
    __slots__ = ("t", "attrs", "kids", "data")

    def __init__(self, t, attrs=None, kids=None, data=None):
        self.t, self.attrs, self.kids, self.data = t, attrs if attrs is not None else [], kids, data

    def get(self, name, default=None):
        for k, v in self.attrs:
            if k == name:
                return v
        return default

    def set(self, name, raw):
        for i, (k, _) in enumerate(self.attrs):
            if k == name:
                self.attrs[i] = (k, raw)
                return
        self.attrs.append((name, raw))

    def remove_attr(self, name):
        self.attrs = [a for a in self.attrs if a[0] != name]

    def s(self, name, default=None):
        v = self.get(name)
        if v is None:
            return default
        return v[4:].decode("utf8")

    def u(self, name, default=None):
        v = self.get(name)
        return default if v is None else U.unpack(v)[0]

    def walk(self):
        stack = [self]
        while stack:
            n = stack.pop()
            yield n
            if n.kids:
                stack.extend(reversed(n.kids))

    def of(self, t):
        return [n for n in self.walk() if n.t == t]


def rs(text):
    b = text.encode("utf8")
    return U.pack(len(b)) + b


def ru(v):
    return U.pack(v)


class Schema:
    def __init__(self, b):
        assert b[:4] == b"PSSG"
        self.attr_count, self.node_count = struct.unpack_from(">II", b, 8)
        self.types, self.attr_names = {}, {}
        self.type_id, self.attr_id = {}, {}
        self.by_name, self.observed = {}, {}
        pos = 16
        def st():
            nonlocal pos
            n = U.unpack_from(b, pos)[0]
            pos += 4
            t = b[pos:pos + n].decode("latin1")
            pos += n
            return t
        for _ in range(self.node_count):
            i = U.unpack_from(b, pos)[0]
            pos += 4
            name = st()
            self.types[i] = name
            self.type_id[name] = i
            c = U.unpack_from(b, pos)[0]
            pos += 4
            for _ in range(c):
                a = U.unpack_from(b, pos)[0]
                pos += 4
                an = st()
                self.attr_names[a] = an
                self.attr_id[(name, an)] = a
                self.by_name.setdefault(an, a)
        self.end = pos
        self.raw = bytes(b[8:pos])


def parse(b):
    """Returns (root N, Schema). Payload slices are memoryviews of b."""
    sc = Schema(b)
    mv = memoryview(b)
    types = sc.types

    def children_ok(pos, end):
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

    root = None
    stack = [(sc.end, None)]
    while stack:
        pos, parent = stack.pop()
        kind, size, asz = H3.unpack_from(b, pos)
        end = pos + 8 + size
        ae = pos + 12 + asz
        p = pos + 12
        attrs = []
        while p < ae:
            aid, l = H2.unpack_from(b, p)
            p += 8
            an = sc.attr_names[aid]
            sc.observed[(types[kind], an)] = aid
            attrs.append((an, bytes(b[p:p + l])))
            p += l
        n = N(types[kind], attrs)
        if parent is None:
            root = n
        else:
            parent.kids.append(n)
        if children_ok(ae, end):
            n.kids = []
            q = ae
            kids = []
            while q < end:
                _, cs, _ = H3.unpack_from(b, q)
                kids.append(q)
                q += 8 + cs
            for q in reversed(kids):
                stack.append((q, n))
        else:
            n.data = mv[ae:end]
    return root, sc


def _fix_order(root):
    # the stack pops in reverse, but kids were pushed reversed, so append order is source order
    return root


def serialize(root, schema):
    """Writes root using schema's type and attribute ids."""
    parts = []

    def size_of(n):
        a = 0
        enc = []
        for name, raw in n.attrs:
            # Node attribute lists omit inherited attributes such as "id", which the schema declares
            # on the base class XXX. Ids are not interchangeable: the game reads each with the
            # layout of its declaring class, so a same-named id from another class desyncs its reader.
            aid = schema.attr_id.get((n.t, name))
            if aid is None:
                aid = schema.observed.get((n.t, name))
            if aid is None:
                aid = schema.attr_id.get(("XXX", name))
            if aid is None:
                # inherited from a base class (e.g. LODVISIBLERENDERNODE.stopTraversal is declared on NODE):
                # use the declaring class when exactly one class declares that attribute
                for base in (("RENDERNODE", "NODE") if n.t.endswith("NODE") else ()):
                    aid = schema.attr_id.get((base, name))
                    if aid is not None:
                        break
            if aid is None:
                decl = [a for (t, an), a in schema.attr_id.items() if an == name]
                if len(decl) == 1:
                    aid = decl[0]
            if aid is None:
                raise KeyError(f"{n.t}.{name} is not declared for that node or its base class")
            enc.append((aid, raw))
            a += 8 + len(raw)
        body = 0
        kids = []
        if n.kids is not None:
            for k in n.kids:
                s, sub = size_of(k)
                body += 8 + s
                kids.append((k, s, sub))
        elif n.data is not None:
            body = len(n.data)
        return 4 + a + body, (enc, a, kids)

    def emit(n, size, info):
        enc, a, kids = info
        parts.append(H3.pack(schema.type_id[n.t], size, a))
        for aid, raw in enc:
            parts.append(H2.pack(aid, len(raw)))
            parts.append(raw)
        if n.kids is not None:
            for k, s, sub in kids:
                emit(k, s, sub)
        elif n.data is not None:
            parts.append(n.data)

    s, info = size_of(root)
    emit(root, s, info)
    total = 8 + len(schema.raw) + 8 + s
    return b"".join([b"PSSG", U.pack(total - 8), schema.raw] + parts)
