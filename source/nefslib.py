"""Read-only DR2 location .nefs lister/extractor (unwraps RSA-wrapped headers)."""
import json, pathlib, struct, sys, zlib
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import paths
import extract_nefs as _m
DR2 = paths.DR2
Archive = _m.Archive

with (DR2 / "dirtrally2.exe").open("rb") as f:
    f.seek(18817416)
    N = int.from_bytes(f.read(128), "little")


def aes_ecb(key, data):
    d = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
    return d.update(data) + d.finalize()


def read_header(path):
    with open(path, "rb") as f:
        first = f.read(0x80)
        if first[:4] == b"NeFS":
            size = struct.unpack_from("<I", first, 0x64)[0]
            f.seek(0)
            return f.read(size), False
        c = int.from_bytes(first, "little")
        intro = bytearray(pow(c, 65537, N).to_bytes(128, "little"))
        intro[126:] = b"\0\0"
        assert intro[:4] == b"NeFS", intro[:16].hex()
        size = struct.unpack_from("<I", intro, 0x64)[0]
        key = bytes.fromhex(bytes(intro[0x24:0x64]).decode())
        rest = f.read(size - 0x80)
        rest = rest[: len(rest) & ~15]
        return bytes(intro) + aes_ecb(key, rest), True


def open_archive(path):
    hdr, wrapped = read_header(path)
    a = Archive(hdr)
    a.wrapped = wrapped
    a.path_on_disk = pathlib.Path(path)
    return a


def extract(a, item, want=None):
    """Returns item's bytes. Files with no block table are read raw and AES-decrypted if flagged."""
    vol, flags = struct.unpack_from("<HH", a.b, a.secondary + a.p6 + item["id"] * 4)
    with a.path_on_disk.open("rb") as f:
        f.seek(item["start"])
        if item["block"] == 0xFFFFFFFF:
            if flags & 2:
                n = (item["size"] + 15) & ~15
                return aes_ecb(a.key, f.read(n))[: item["size"]]
            return f.read(item["size"])
        out = bytearray()
        prev = 0
        for i in range((item["size"] + 65535) // 65536):
            end = struct.unpack_from("<I", a.b, a.p4 + 4 * (item["block"] + i))[0]
            blk = f.read(end - prev)
            prev = end
            if flags & 2:
                blk = aes_ecb(a.key, blk[: len(blk) & ~15]) + blk[len(blk) & ~15:]
            if flags & 1:
                # Incompressible chunks are stored raw at full chunk size.
                if len(blk) < 65536:
                    try:
                        blk = zlib.decompress(blk, -15)
                    except zlib.error:
                        if len(blk) < item["size"] - len(out):
                            raise
            out.extend(blk[: min(65536, item["size"] - len(out))])
            if want and len(out) >= want:
                return bytes(out[:want])
        return bytes(out)
