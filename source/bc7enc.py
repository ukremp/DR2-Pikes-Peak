"""Minimal BC7 encoder (mode 6 only: one subset, RGBA 7.7.7.7 + p-bit endpoints, 4-bit indices).

Good enough for menu pictures. Input: HxW RGBA uint8 array, H and W multiples of 4. Output: bytes, blocks row-major.
"""
import numpy as np

W4 = np.array([0, 4, 9, 13, 17, 21, 26, 30, 34, 38, 43, 47, 51, 55, 60, 64], dtype=np.int32)


def _blocks(img):
    h, w, _ = img.shape
    b = img.reshape(h // 4, 4, w // 4, 4, 4).transpose(0, 2, 1, 3, 4).reshape(-1, 16, 4)
    return b.astype(np.float64)


def _quant(e):
    """8-bit endpoint values -> (7-bit values, p-bit) minimising error, one p-bit per endpoint."""
    best = None
    for p in (0, 1):
        q = np.clip(np.rint((e - p) / 2.0), 0, 127)
        r = q * 2 + p
        err = ((r - e) ** 2).sum(axis=1)
        if best is None:
            best = (q.copy(), np.full(len(e), p), err, r)
        else:
            m = err < best[2]
            best[0][m] = q[m]; best[1][m] = p; best[2][m] = err[m]; best[3][m] = r[m]
    return best[0].astype(np.int64), best[1].astype(np.int64), best[3]


def encode_bc1(img):
    """BC1 (4-colour mode, no alpha): endpoints along the block's principal axis, RGB565, 2-bit indices."""
    px = _blocks(img)[:, :, :3]
    n = len(px)
    mean = px.mean(axis=1, keepdims=True)
    c = px - mean
    cov = np.einsum("nki,nkj->nij", c, c)
    axis = np.ones((n, 3)) / np.sqrt(3)
    for _ in range(8):
        axis = np.einsum("nij,nj->ni", cov, axis)
        axis /= np.maximum(np.linalg.norm(axis, axis=1, keepdims=True), 1e-9)
    t = np.einsum("nki,ni->nk", c, axis)
    e0 = np.clip(mean[:, 0] + axis * t.max(axis=1, keepdims=True), 0, 255)
    e1 = np.clip(mean[:, 0] + axis * t.min(axis=1, keepdims=True), 0, 255)

    def q565(e):
        r = np.rint(e[:, 0] * 31 / 255).astype(np.int64); g = np.rint(e[:, 1] * 63 / 255).astype(np.int64)
        b = np.rint(e[:, 2] * 31 / 255).astype(np.int64)
        return (r << 11) | (g << 5) | b, np.stack([(r << 3) | (r >> 2), (g << 2) | (g >> 4), (b << 3) | (b >> 2)], 1)
    c0, r0 = q565(e0); c1, r1 = q565(e1)
    swap = c0 < c1                                  # 4-colour mode needs c0 > c1
    c0s, c1s = np.where(swap, c1, c0), np.where(swap, c0, c1)
    r0s, r1s = np.where(swap[:, None], r1, r0), np.where(swap[:, None], r0, r1)
    eq = c0s == c1s                                 # flat block: any index 0 is exact
    pal = np.stack([r0s, r1s, (2 * r0s + r1s) // 3, (r0s + 2 * r1s) // 3], 1).astype(np.float64)   # (N,4,3)
    d = ((px[:, :, None, :] - pal[:, None, :, :]) ** 2).sum(axis=3)
    idx = d.argmin(axis=2).astype(np.int64)
    idx[eq] = 0
    bits = (idx << (2 * np.arange(16))).sum(axis=1)
    out = np.zeros((n, 8), dtype=np.uint8)
    out[:, 0] = c0s & 0xff; out[:, 1] = c0s >> 8; out[:, 2] = c1s & 0xff; out[:, 3] = c1s >> 8
    for k in range(4):
        out[:, 4 + k] = (bits >> (8 * k)) & 0xff
    return out.tobytes()


def encode(img):
    px = _blocks(img)                                   # (N,16,4)
    n = len(px)
    mean = px.mean(axis=1, keepdims=True)
    c = px - mean
    cov = np.einsum("nki,nkj->nij", c, c)
    axis = np.ones((n, 4)) / 2.0
    for _ in range(8):                                  # power iteration for the principal axis
        axis = np.einsum("nij,nj->ni", cov, axis)
        axis /= np.maximum(np.linalg.norm(axis, axis=1, keepdims=True), 1e-9)
    t = np.einsum("nki,ni->nk", c, axis)
    e0 = mean[:, 0] + axis * t.min(axis=1, keepdims=True)
    e1 = mean[:, 0] + axis * t.max(axis=1, keepdims=True)
    e0 = np.clip(e0, 0, 255); e1 = np.clip(e1, 0, 255)
    q0, p0, r0 = _quant(e0)
    q1, p1, r1 = _quant(e1)
    pal = ((64 - W4)[None, :, None] * r0[:, None, :] + W4[None, :, None] * r1[:, None, :] + 32) // 64   # (N,16,4)
    d = ((px[:, :, None, :] - pal[:, None, :, :]) ** 2).sum(axis=3)                                    # (N,16px,16idx)
    idx = d.argmin(axis=2).astype(np.int64)
    swap = idx[:, 0] >= 8                               # the anchor index has an implicit 0 top bit
    q0s, q1s = q0.copy(), q1.copy()
    q0s[swap], q1s[swap] = q1[swap], q0[swap]
    p0s, p1s = p0.copy(), p1.copy()
    p0s[swap], p1s[swap] = p1[swap], p0[swap]
    idx[swap] = 15 - idx[swap]
    bits = np.zeros((n, 128), dtype=np.uint8)
    pos = 0

    def put(vals, nbits):
        nonlocal pos
        for k in range(nbits):
            bits[:, pos + k] = (vals >> k) & 1
        pos += nbits

    put(np.full(n, 1 << 6, dtype=np.int64), 7)          # mode 6
    for ch in range(4):                                 # R0 R1 G0 G1 B0 B1 A0 A1
        put(q0s[:, ch], 7); put(q1s[:, ch], 7)
    put(p0s, 1); put(p1s, 1)
    put(idx[:, 0], 3)
    for k in range(1, 16):
        put(idx[:, k], 4)
    assert pos == 128
    return np.packbits(bits, axis=1, bitorder="little").tobytes()
