"""Writes a small plain nefs 2.0 archive (unwrapped header, zlib 64 KB blocks, SHA-256 per 8 MB data block,
the last block hashed unpadded) from {"dir/dir/file": bytes}. Same conventions as stock DR2 location archives:
directory entries point at their first child, files at themselves, children of a directory are alphabetical and
chained through the sibling table, flag 4 = directory, 1 = zlib, 16 = last sibling."""
import hashlib, struct, zlib

CHUNK = 0x10000
HASH_BLOCK = 0x100 << 15


class Lazy:
    """A file whose bytes are produced on demand (for multi-GB archives); size must be known up front."""
    def __init__(self, size, read):
        self.size, self.read = size, read

    def __len__(self):
        return self.size


def write(path, files, key_hex=b"0" * 64, user_tail=bytes(16)):
    """files: {"a/b/c": bytes or Lazy}. Lazy payloads are compressed to a side file first, so memory stays small."""
    import concurrent.futures as cf, os, shutil
    path = __import__("pathlib").Path(path)
    if any(isinstance(v, Lazy) for v in files.values()):
        return _write_streaming(path, files, key_hex, user_tail)
    return _write_memory(path, files, key_hex, user_tail)


def _compress(ch):
    co = zlib.compressobj(6, wbits=-15); c = co.compress(ch) + co.flush()
    if len(c) >= CHUNK:
        assert len(ch) == CHUNK; c = ch
    return c


def _write_streaming(path, files, key_hex, user_tail):
    import concurrent.futures as cf, os
    side = path.with_suffix(path.suffix + ".data.tmp")
    order = sorted(files)                          # payload order does not matter; directory order comes later
    loc = {}                                       # path -> (start_rel, first_block, nblocks)
    ends = []
    pos = 0
    sha = []                                       # running per-hash-block digests
    cur = hashlib.sha256(); cur_len = 0
    with side.open("wb") as out, cf.ThreadPoolExecutor() as pool:
        def emit(bts):
            nonlocal pos, cur, cur_len
            out.write(bts); pos += len(bts)
            mv = memoryview(bts)
            while len(mv):
                take = min(len(mv), HASH_BLOCK - cur_len)
                cur.update(mv[:take]); cur_len += take; mv = mv[take:]
                if cur_len == HASH_BLOCK:
                    sha.append(cur.digest()); cur = hashlib.sha256(); cur_len = 0
        for p in order:
            v = files[p]
            data = v.read() if isinstance(v, Lazy) else v
            assert len(data) == len(v), p
            emit(bytes((-pos) % 16))
            start, first = pos, len(ends)
            total = 0
            for c in pool.map(_compress, (data[k:k + CHUNK] for k in range(0, max(len(data), 1), CHUNK))):
                emit(c); total += len(c); ends.append(total)
            loc[p] = (start, first)
        if cur_len:
            sha.append(cur.digest())
    hdr = _header(path, files, loc, ends, sha, pos, key_hex, user_tail)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("wb") as out, side.open("rb") as src:
        out.write(hdr["bytes"]); out.write(bytes(hdr["data_offset"] - len(hdr["bytes"])))
        while chunk := src.read(1 << 24):
            out.write(chunk)
    side.unlink()
    os.replace(tmp, path)
    return dict(bytes=hdr["data_offset"] + pos, entries=hdr["entries"], header=len(hdr["bytes"]), data_offset=hdr["data_offset"])


def _header(path, files, loc, ends, sha, payload_len, key_hex, user_tail):
    tree = {}
    for p in files:
        node = tree
        parts = p.split("/")
        for d in parts[:-1]:
            node = node.setdefault(d, {})
        node[parts[-1]] = p
    entries = []

    def visit(node, parent):
        ids = []
        for name in sorted(node):
            i = len(entries)
            entries.append([name, i if parent is None else parent, isinstance(node[name], dict), node[name], []])
            ids.append(i)
            if isinstance(node[name], dict):
                entries[i][4] = visit(node[name], i)
        return ids
    roots = visit(tree, None)
    n = len(entries)
    strings = sorted({e[0] for e in entries} | {path.name})
    names, off = b"", {}
    for s in strings:
        off[s] = len(names); names += s.encode() + b"\0"
    sibling = {}
    groups = [roots] + [e[4] for e in entries if e[2]]
    for g in groups:
        for a, b in zip(g, g[1:]):
            sibling[a] = b
        if g:
            sibling[g[-1]] = g[-1]
    last = {g[-1] for g in groups if g}
    p1 = 0x100; p2 = p1 + 20 * n; p3 = p2 + 20 * n
    names += bytes((-(p3 + len(names))) % 16)
    p4 = p3 + len(names)
    btab = struct.pack(f"<{len(ends)}I", *ends)
    p5 = p4 + len(btab); p6 = p5 + 16; p7 = p6 + 4 * n; p8 = p7 + 8 * n
    toc = p8 + 32 * len(sha); toc += (-toc) % 0x80
    data_off = (toc + 0xFFFF) & ~0xFFFF
    h = bytearray(toc)
    h[0:4] = b"NeFS"; h[0x24:0x64] = key_hex
    struct.pack_into("<III", h, 0x64, toc, 0x20000, n)
    h[0x70:0x80] = user_tail
    struct.pack_into("<HH8I", h, 0x80, 1, HASH_BLOCK >> 15, p1, p6, p2, p7, p3, p4, p5, p8)
    for i, (name, parent, is_dir, p, kids) in enumerate(entries):
        if is_dir:
            E = (0, i, 0, i); S = (parent, kids[0] if kids else i, off[name], 0, i); flags = 4
        else:
            start, first = loc[p]
            E = (data_off + start, i, first, i); S = (parent, i, off[name], len(files[p]), i); flags = 1
        if i in last:
            flags |= 16
        struct.pack_into("<QIII", h, p1 + 20 * i, *E)
        struct.pack_into("<5I", h, p2 + 20 * i, *S)
        struct.pack_into("<HH", h, p6 + 4 * i, 0, flags)
        struct.pack_into("<II", h, p7 + 8 * i, sibling[i], i)
    h[p3:p3 + len(names)] = names
    h[p4:p4 + len(btab)] = btab
    struct.pack_into("<QII", h, p5, data_off + payload_len, off[path.name], data_off)
    for k, d in enumerate(sha):
        h[p8 + 32 * k:p8 + 32 * k + 32] = d
    h[4:0x24] = hashlib.sha256(bytes(h[:4]) + bytes(h[0x24:toc])).digest()
    return dict(bytes=bytes(h), data_offset=data_off, entries=n)


def _write_memory(path, files, key_hex=b"0" * 64, user_tail=bytes(16)):
    # ---- tree
    tree = {}
    for p, data in files.items():
        node = tree
        parts = p.split("/")
        for d in parts[:-1]:
            node = node.setdefault(d, {})
            assert isinstance(node, dict), p
        node[parts[-1]] = data
    entries = []     # [name, parent_id, is_dir, data]

    def visit(node, parent):
        ids = []
        for name in sorted(node):
            i = len(entries)
            entries.append([name, i if parent is None else parent, isinstance(node[name], dict), node[name]])
            ids.append(i)
            if isinstance(node[name], dict):
                entries[i].append(visit(node[name], i))
            else:
                entries[i].append([])
        return ids
    roots = visit(tree, None)
    n = len(entries)
    # ---- names
    strings = sorted({e[0] for e in entries} | {path.name})
    names, off = b"", {}
    for s in strings:
        off[s] = len(names); names += s.encode() + b"\0"
    # ---- data
    payload, blocks = bytearray(), []
    first_block, start_rel = {}, {}
    for i, (name, parent, is_dir, data, kids) in enumerate(entries):
        if is_dir:
            continue
        payload += bytes((-len(payload)) % 16)
        start_rel[i] = len(payload)
        first_block[i] = len(blocks)
        total = 0
        for k in range(0, max(len(data), 1), CHUNK):
            ch = data[k:k + CHUNK]
            co = zlib.compressobj(6, wbits=-15); c = co.compress(ch) + co.flush()
            if len(c) >= CHUNK:
                assert len(ch) == CHUNK; c = ch
            payload += c; total += len(c); blocks.append(total)
    # ---- sibling chains
    sibling = {}
    groups = [roots] + [e[4] for e in entries if e[2]]
    for g in groups:
        for a, b in zip(g, g[1:]):
            sibling[a] = b
        if g:
            sibling[g[-1]] = g[-1]
    last = {g[-1] for g in groups if g}
    # ---- layout
    p1 = 0x100
    p2 = p1 + 20 * n
    p3 = p2 + 20 * n
    names += bytes((-(p3 + len(names))) % 16)
    p4 = p3 + len(names)
    btab = struct.pack(f"<{len(blocks)}I", *blocks)
    p5 = p4 + len(btab)
    p6 = p5 + 16
    p7 = p6 + 4 * n
    p8 = p7 + 8 * n
    nhash = (len(payload) + HASH_BLOCK - 1) // HASH_BLOCK
    toc = p8 + 32 * nhash
    toc += (-toc) % 0x80
    data_off = (toc + 0xFFFF) & ~0xFFFF
    size = data_off + len(payload)
    h = bytearray(toc)
    h[0:4] = b"NeFS"
    h[0x24:0x64] = key_hex
    struct.pack_into("<III", h, 0x64, toc, 0x20000, n)
    h[0x70:0x80] = user_tail
    struct.pack_into("<HH8I", h, 0x80, 1, HASH_BLOCK >> 15, p1, p6, p2, p7, p3, p4, p5, p8)
    for i, (name, parent, is_dir, data, kids) in enumerate(entries):
        if is_dir:
            E = (0, i, 0, i); S = (parent, kids[0] if kids else i, off[name], 0, i); flags = 4
        else:
            E = (data_off + start_rel[i], i, first_block[i], i); S = (parent, i, off[name], len(data), i); flags = 1
        if i in last:
            flags |= 16
        struct.pack_into("<QIII", h, p1 + 20 * i, *E)
        struct.pack_into("<5I", h, p2 + 20 * i, *S)
        struct.pack_into("<HH", h, p6 + 4 * i, 0, flags)
        struct.pack_into("<II", h, p7 + 8 * i, sibling[i], i)
    h[p3:p3 + len(names)] = names
    h[p4:p4 + len(btab)] = btab
    struct.pack_into("<QII", h, p5, size, off[path.name], data_off)
    for k in range(nhash):
        h[p8 + 32 * k:p8 + 32 * k + 32] = hashlib.sha256(payload[k * HASH_BLOCK:(k + 1) * HASH_BLOCK]).digest()
    h[4:0x24] = hashlib.sha256(bytes(h[:4]) + bytes(h[0x24:toc])).digest()
    path.write_bytes(bytes(h) + bytes(data_off - toc) + bytes(payload))
    return dict(bytes=size, entries=n, header=toc, data_offset=data_off)
