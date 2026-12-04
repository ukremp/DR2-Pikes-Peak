"""Adds textures to a DR2 frontend bundle (pssg): each new texture is a copy of an existing TEXTURE node (same size
and format) with a new id and new pixel data, inserted right after the template. Database, library and file sizes
are grown to match. Big-endian PSSG: node = u32 type, u32 size (after this field), u32 attr bytes, attrs, children."""
import struct

be = lambda f, b, o: struct.unpack_from(">" + f, b, o)


def children(b, start, end):
    out, p = [], start
    while p < end:
        t, size, asz = be("III", b, p)
        out.append((p, p + 8 + size, t, p + 12 + asz))
        p += 8 + size
    assert p == end
    return out


def attrs(b, start, attr_end):
    out, p = [], start + 12
    while p < attr_end:
        aid, n = be("II", b, p)
        out.append((aid, b[p + 8:p + 8 + n]))
        p += 8 + n
    return out


def pack_node(t, attr_list, body):
    a = b"".join(struct.pack(">II", aid, len(v)) + v for aid, v in attr_list)
    return struct.pack(">III", t, 4 + len(a) + len(body), len(a)) + a + body


def _layout(b):
    assert b[:4] == b"PSSG" and be("I", b, 4)[0] == len(b) - 8
    p = 16
    for _ in range(be("I", b, 12)[0]):
        p += 4; p += 4 + be("I", b, p)[0]
        cnt = be("I", b, p)[0]; p += 4
        for _ in range(cnt):
            p += 4; p += 4 + be("I", b, p)[0]
    (db,) = children(b, p, len(b))
    lib = children(b, db[3], db[1])[0]
    return db, lib


def texture_ids(b):
    db, lib = _layout(b)
    out = {}
    for node in children(b, lib[3], lib[1]):
        for aid, v in attrs(b, node[0], node[3]):
            if len(v) > 4 and be("I", v, 0)[0] == len(v) - 4:
                out[v[4:].decode("latin1")] = (node, aid)
    return out


def template_info(b, template_id):
    node, id_attr = texture_ids(b)[template_id]
    blk = children(b, node[3], node[1]); assert len(blk) == 1
    data = children(b, blk[0][3], blk[0][1]); assert len(data) == 1
    a = {}
    names = {}
    return dict(node=node, id_attr=id_attr, blk=blk[0], data=data[0], data_size=data[0][1] - data[0][3])


def inject(pssg, template_id, textures):
    """textures: [(new_id, pixel_bytes)], each pixel block exactly the template's size."""
    b = bytes(pssg)
    ids = texture_ids(b)
    ti = template_info(b, template_id)
    node, id_attr, blk, data = ti["node"], ti["id_attr"], ti["blk"], ti["data"]
    new = b""
    for name, pix in textures:
        assert name not in ids, name
        assert len(pix) == ti["data_size"], (name, len(pix), ti["data_size"])
        at = [(aid, struct.pack(">I", len(name)) + name.encode() if aid == id_attr else v) for aid, v in attrs(b, node[0], node[3])]
        dnode = pack_node(data[2], attrs(b, data[0], data[3]), pix)
        bnode = pack_node(blk[2], attrs(b, blk[0], blk[3]), dnode)
        new += pack_node(node[2], at, bnode)
    db, lib = _layout(b)
    out = bytearray(b[:node[1]] + new + b[node[1]:])
    for start in (db[0], lib[0]):
        struct.pack_into(">I", out, start + 4, be("I", out, start + 4)[0] + len(new))
    struct.pack_into(">I", out, 4, len(out) - 8)
    return bytes(out)


def texture_attrs(b, tex_id):
    """Readable attributes of a texture (width, height, texelFormat...) using the schema's attribute names."""
    p = 16; names = {}
    for _ in range(be("I", b, 12)[0]):
        p += 4; n = be("I", b, p)[0]; p += 4 + n
        cnt = be("I", b, p)[0]; p += 4
        for _ in range(cnt):
            aid = be("I", b, p)[0]; p += 4; n = be("I", b, p)[0]; names[aid] = b[p + 4:p + 4 + n].decode(); p += 4 + n
    node, _ = texture_ids(b)[tex_id]
    out = {}
    for aid, v in attrs(b, node[0], node[3]):
        k = names.get(aid, aid)
        out[k] = be("I", v, 0)[0] if len(v) == 4 else (v[4:].decode("latin1") if len(v) > 4 and be("I", v, 0)[0] == len(v) - 4 else v.hex())
    return out
