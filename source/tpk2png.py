"""Decodes TPK textures (128-byte header, then the pixel blocks) to PNG: python tpk2png.py FILE.tpk ...
writes FILE.fmt<DXGI>.png next to each file. dds() is shared with extract_inputs.py (tpk_png, texture_png)."""
import sys, struct, pathlib
from PIL import Image
import io
def dds(w, h, dxgi, data):
    hdr = struct.pack("<4sIIIIIII44x", b"DDS ", 124, 0x1007 | 0x80000, h, w, len(data), 0, 1)
    pf = struct.pack("<II4sIIIII", 32, 4, b"DX10", 0, 0, 0, 0, 0)
    caps = struct.pack("<IIIII", 0x1000, 0, 0, 0, 0)
    dx10 = struct.pack("<IIIII", dxgi, 3, 0, 1, 0)
    return hdr + pf + caps + dx10 + data
FMT = {0x16: 71, 0x18: 77, 0x19: 98}   # guesses: BC1, BC3, BC7 (sRGB variants 72/78/99)
if __name__ == "__main__":
    for p in sys.argv[1:]:
        b = pathlib.Path(p).read_bytes()
        fmt, w, h = struct.unpack_from("<III", b, 0x28)
        data = b[0x80:]
        for code in ([FMT[fmt]] if fmt in FMT else []) + [71, 77, 98]:
            try:
                im = Image.open(io.BytesIO(dds(w, h, code, data))); im.load()
                out = pathlib.Path(p).with_suffix(f".fmt{code}.png"); im.convert("RGB").save(out); print(p, hex(fmt), w, h, "dxgi", code, "->", out.name); break
            except Exception as e:
                print(p, "dxgi", code, "failed:", e)
