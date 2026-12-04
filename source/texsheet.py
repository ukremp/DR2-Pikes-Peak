"""Contact sheets of pssg textures, for choosing objects by eye.

  pssg_texture_image(texture_node) -> PIL image (first mip; DXT1/3/5, BC4/5/7 through PIL's DDS reader)
  sheet([(label, image), ...], path, cell=256)
"""
import io, struct
from PIL import Image, ImageDraw

FOURCC = {"dxt1": b"DXT1", "dxt1_srgb": b"DXT1", "dxt3": b"DXT3", "dxt3_srgb": b"DXT3", "dxt5": b"DXT5",
          "dxt5_srgb": b"DXT5", "ati1": b"ATI1", "ati2": b"ATI2"}
DXGI = {"bc7": 98, "bc7_srgb": 99, "bc4": 80, "bc5": 83}


def _dds(w, h, fmt, data):
    if fmt in FOURCC:
        pf = struct.pack("<2I4s5I", 32, 4, FOURCC[fmt], 0, 0, 0, 0, 0)
        hdr = struct.pack("<7I", 124, 0x1 | 0x2 | 0x4 | 0x1000, h, w, 0, 0, 1) + b"\0" * 44 + pf + struct.pack("<5I", 0x1000, 0, 0, 0, 0)
        return b"DDS " + hdr + data
    if fmt in DXGI:
        pf = struct.pack("<2I4s5I", 32, 4, b"DX10", 0, 0, 0, 0, 0)
        hdr = struct.pack("<7I", 124, 0x1 | 0x2 | 0x4 | 0x1000, h, w, 0, 0, 1) + b"\0" * 44 + pf + struct.pack("<5I", 0x1000, 0, 0, 0, 0)
        return b"DDS " + hdr + struct.pack("<5I", DXGI[fmt], 3, 0, 1, 0) + data
    raise ValueError(fmt)


def pssg_texture_image(t):
    w, h = t.u("width"), t.u("height")
    fmt = (t.s("texelFormat") or "").lower()
    blob = b""
    for n in t.walk():
        if n.t == "TEXTUREIMAGEBLOCKDATA" and n.data is not None:
            blob = bytes(n.data)
            break
    if fmt in ("ui8x4", "u8x4"):
        return Image.frombytes("RGBA", (w, h), blob[:w * h * 4])
    bs = 8 if fmt.startswith(("dxt1", "ati1", "bc4")) else 16
    size = max(1, (w + 3) // 4) * max(1, (h + 3) // 4) * bs
    return Image.open(io.BytesIO(_dds(w, h, fmt, blob[:size]))).convert("RGB")


def sheet(items, path, cell=256, cols=6):
    rows = (len(items) + cols - 1) // cols
    out = Image.new("RGB", (cols * cell, rows * (cell + 18)), (28, 28, 28))
    d = ImageDraw.Draw(out)
    for k, (label, im) in enumerate(items):
        x, y = (k % cols) * cell, (k // cols) * (cell + 18)
        if im is not None:
            im = im.copy(); im.thumbnail((cell - 4, cell - 4))
            out.paste(im, (x + 2, y + 18))
        d.text((x + 3, y + 3), label[:40], fill=(230, 230, 230))
    out.save(path)
    return path
