"""Extracts every file the build reads from ROOT rather than straight from the game folders (list: inputs.json).

Each inputs.json entry:
  out      the file under ROOT that the build reads (written here)
  game     "dr1" or "dr2": the game folder `source` is relative to
  source   the game file the bytes come from (named by InputMismatch)
  entry    the path inside that archive, or null for a loose file
  method   copy         the loose file itself
           nefs         an archive with its own header (DR2 locations\\*.nefs, game\\game.nefs)
           exe_nefs     a DR2 archive whose header is inside dirtrally2.exe; source = its data volume
                        (game\\game.dat, game\\game_1.dat, ...). game\\game.nefs is accepted too (header at its start).
                        These are the archives get_dr2() reads.
           tpk_png      a TPK texture of DR1's game.bin (header inside drt.exe), decoded as DDS format `dxgi` and
                        saved as an RGB PNG (what tpk2png.py writes)
           texture_png  a texture of a DR2 frontend bundle (the bundle is read as exe_nefs), decoded as DDS format
                        `dxgi`, cropped to `crop` [left, top, right, bottom] when given, saved as an RGB PNG
  params   gunzip (copy, nefs: the file is gzip, keep it unpacked), dxgi, texture, crop (see above)
  sha256   SHA-256 (upper-case hex) the output must have
  verify   optional, default true. false = the friend's own version is used whatever it is (the menus: build_menu.py
           builds from any game_1.dat); sha256 then records the stock bytes, for reference.

extract_all() raises InputMismatch when an output differs from its sha256. This is the build's "input files match"
check: it hashes the bytes the build uses instead of whole multi-GB archives. Never writes game files.

  python extract_inputs.py [OUT_OR_PREFIX ...]     everything, or the entries named (a prefix ends in /);
                                                   game folders and ROOT from paths.py; exit 2 on a mismatch
"""
import hashlib
import io
import json
import os
import pathlib
import re
import struct
import sys
import zlib

SRC = pathlib.Path(__file__).resolve().parent
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
import paths  # noqa: E402  (also puts source/vendor on sys.path)

INPUTS = SRC / "inputs.json"
METHODS = ("copy", "nefs", "exe_nefs", "tpk_png", "texture_png")


class InputMismatch(Exception):
    """An output differs from its inputs.json SHA-256. actual None: the game file or archive entry is missing, or
    the file cannot be read (reason says which; the original exception is the __cause__)."""

    def __init__(self, out, source, expected, actual, entry=None, reason="not found"):
        what = "%s -> %s" % (entry, out) if entry else out
        got = reason if actual is None else "SHA-256 %s, expected %s" % (actual, expected)
        super().__init__("%s is not stock (%s: %s)" % (source, what, got))
        self.out, self.source, self.expected, self.actual = out, source, expected, actual


class Missing(LookupError):
    """A game file has no such archive entry (or texture): the file is not the stock one."""


def load():
    return json.loads(pathlib.Path(INPUTS).read_text(encoding="utf-8"))


def selected(e, only):
    """only: None (all) or a set of out paths and prefixes ending in '/'."""
    return only is None or any(e["out"] == o or (o.endswith("/") and e["out"].startswith(o)) for o in only)


def _gunzip(d, params):
    return zlib.decompress(d, 31) if params.get("gunzip") else d


def _png(im, crop=None):
    im = im.convert("RGB")
    if crop:
        im = im.crop(tuple(crop))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    return buf.getvalue()


def _decode_dds(w, h, dxgi, data):
    from PIL import Image
    from tpk2png import dds
    im = Image.open(io.BytesIO(dds(w, h, dxgi, data)))
    im.load()
    return im


# ---------------------------------------------------------------- DR2's own archives (get_dr2.py's set)
def _exe_archives(exe_bytes):
    import extract_nefs as en
    for m in re.finditer(b"NeFS", exe_bytes):
        base = m.start()
        if base + 0x100 < len(exe_bytes) and en.u32(exe_bytes, base + 0x68) == 0x20000:
            yield en.Archive(exe_bytes, base)


def _game_nefs(path):
    import extract_nefs as en
    with open(path, "rb") as f:
        first = f.read(128)
        f.seek(0)
        return en.Archive(f.read(en.u32(first, 0x64)))


def _index(archive):
    """archive path -> first non-folder item (extract_nefs.Archive, secondary tables located)."""
    out = {}
    for it in archive.inventory():
        if not it["flags"] & 4:
            out.setdefault(it["path"], it)
    return out


class _Volume:
    """One DR2 archive of the game's own set: its header (exe or game.nefs) and its data folder."""

    def __init__(self, exe, volume, exe_bytes=None):
        volume = pathlib.Path(volume)
        if volume.name == "game.nefs":
            self.archive = _game_nefs(volume)
        else:
            exe_bytes = exe_bytes if exe_bytes is not None else pathlib.Path(exe).read_bytes()
            found = [a for a in _exe_archives(exe_bytes) if a.volumes[0] == volume.name]
            if len(found) != 1:
                raise Missing("no archive header for %s in %s" % (volume.name, exe))
            self.archive = found[0]
            self.archive.locate_secondary()
        self.data_dir = volume.parent
        self.items = _index(self.archive)

    def read(self, entry):
        if entry not in self.items:
            raise Missing("%s not in %s" % (entry, self.archive.volumes[0]))
        return self.archive.extract(self.items[entry], self.data_dir)


def exe_nefs_read(exe, volume, entry):
    """Bytes of `entry` in the DR2 archive whose data is the file `volume` and whose header is inside `exe`."""
    return _Volume(exe, volume).read(entry)


def get_dr2(dr2, out, want):
    """get_dr2.py: writes the named files (or prefixes ending in *) of game\\game.nefs and the exe-headed archives
    to out/<volume>__<path with / -> __>. Returns the files written."""
    dr2, out = pathlib.Path(dr2), pathlib.Path(out)
    out.mkdir(parents=True, exist_ok=True)
    want = set(want)
    archs = [_game_nefs(dr2 / "game" / "game.nefs")]
    for a in _exe_archives((dr2 / "dirtrally2.exe").read_bytes()):
        a.locate_secondary()
        archs.append(a)
    written = []
    for a in archs:
        for it in a.inventory():
            if it["flags"] & 4:
                continue
            if it["path"] in want or any(w.endswith("*") and it["path"].startswith(w[:-1]) for w in want):
                t = out / (it["volume"] + "__" + it["path"].replace("/", "__"))
                t.write_bytes(a.extract(it, dr2 / "game"))
                written.append(t)
    return written


# ---------------------------------------------------------------- readers, opened once per extract_all call
class _Readers:
    def __init__(self, dr1, dr2):
        self.roots = {"dr1": pathlib.Path(dr1), "dr2": pathlib.Path(dr2)}
        self.open = {}

    def _get(self, key, make):
        if key not in self.open:
            self.open[key] = make()
        return self.open[key]

    def nefs(self, path):
        import nefs_read

        def make():
            a = nefs_read.Archive(path)
            idx = {}
            for it in a.items():
                if not it["is_dir"]:
                    idx.setdefault(it["path"], it)
            return a, idx
        return self._get(("nefs", path), make)

    def volume(self, path):
        dr2 = self.roots["dr2"]
        exe_bytes = None if path.name == "game.nefs" else self._get(("exe", dr2), (dr2 / "dirtrally2.exe").read_bytes)
        return self._get(("volume", path), lambda: _Volume(dr2 / "dirtrally2.exe", path, exe_bytes))

    def game_bin(self):
        import dr1nefs

        def make():
            g = dr1nefs.GameBin(self.roots["dr1"])
            idx = {}
            for it in g.items():
                idx.setdefault(it["path"], it)
            return g, idx
        return self._get(("game.bin",), make)

    def bundle(self, path, entry):
        return self._get(("bundle", path, entry), lambda: self.volume(path).read(entry))

    def produce(self, e):
        """The output bytes of entry e and the game file they come from."""
        src = self.roots[e["game"]] / e["source"]
        p, m = e.get("params") or {}, e["method"]
        if m == "copy":
            return _gunzip(src.read_bytes(), p), src
        if m == "nefs":
            a, idx = self.nefs(src)
            if e["entry"] not in idx:
                raise Missing("%s not in %s" % (e["entry"], src))
            with src.open("rb") as f:
                return _gunzip(a.read(idx[e["entry"]], f), p), src
        if m == "exe_nefs":
            return self.volume(src).read(e["entry"]), src
        if m == "tpk_png":
            g, idx = self.game_bin()
            if e["entry"] not in idx:
                raise Missing("%s not in %s" % (e["entry"], src))
            b = g.extract(idx[e["entry"]])
            fmt, w, h = struct.unpack_from("<III", b, 0x28)
            return _png(_decode_dds(w, h, p["dxgi"], b[0x80:])), src
        if m == "texture_png":
            return _png(_texture(self.bundle(src, e["entry"]), p["texture"], p["dxgi"]), p.get("crop")), src
        raise ValueError("unknown method %s (%s)" % (m, e["out"]))


def _texture(bundle, texture_id, dxgi):
    """A TEXTURE node of a frontend bundle (pssg), decoded."""
    from pssglib import Pssg
    p = Pssg(bundle)
    for n in p.of_type("TEXTURE"):
        if n["a"].get("id") == texture_id:
            data = p.nodes[p.nodes[n["kids"][0]]["kids"][0]]          # TEXTUREIMAGEBLOCK / ...DATA
            assert data["t"] == "TEXTUREIMAGEBLOCKDATA", data["t"]
            return _decode_dds(n["a"]["width"], n["a"]["height"], dxgi, bundle[data["off"]:data["end"]])
    raise Missing("texture %s not in the bundle" % texture_id)


def _write(target, data):
    target.parent.mkdir(parents=True, exist_ok=True)
    part = target.with_name(target.name + ".part")
    part.write_bytes(data)
    os.replace(part, target)


def extract_all(dr1, dr2, root, only=None):
    """Writes every inputs.json entry (or those `only` selects) under root and returns their paths, in list order.
    Raises InputMismatch, before writing that file, when an output's SHA-256 differs from its entry, or its game
    file / archive entry is missing, or the file cannot be read (a damaged or patched block, header or picture)."""
    readers = _Readers(dr1, dr2)
    root = pathlib.Path(root)
    written = []
    for e in load():
        if not selected(e, only):
            continue
        src = readers.roots[e["game"]] / e["source"]
        try:
            data, src = readers.produce(e)
        except (FileNotFoundError, Missing) as x:
            missing = getattr(x, "filename", None) or src
            raise InputMismatch(e["out"], pathlib.Path(missing), e["sha256"].upper(), None, e.get("entry")) from x
        except MemoryError:
            raise
        except Exception as x:                     # zlib, struct, AES, header asserts, PIL decode, ...
            raise InputMismatch(e["out"], src, e["sha256"].upper(), None, e.get("entry"),
                                "unreadable (%s: %s)" % (type(x).__name__, x)) from x
        actual = hashlib.sha256(data).hexdigest().upper()
        if e.get("verify", True) and actual != e["sha256"].upper():
            raise InputMismatch(e["out"], src, e["sha256"].upper(), actual, e.get("entry"))
        target = root / e["out"]
        _write(target, data)
        written.append(target)
    return written


def main(argv):
    only = set(argv) or None
    try:
        got = extract_all(paths.DR1, paths.DR2, paths.ROOT, only)
    except InputMismatch as e:
        print("input mismatch: %s" % e)
        return 2
    for p in got:
        print(p.relative_to(paths.ROOT).as_posix())
    print("%d files extracted" % len(got))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
