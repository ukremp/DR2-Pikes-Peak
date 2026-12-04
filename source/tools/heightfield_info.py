r"""Decodes a location's landscape.heightfield: chunks, the height grid frame, the distant-forest sprite types (TTYP)
and the forest map (TREE), and draws the forest map (north up) with the stage roads.

  python heightfield_info.py pikes                      the installed Pikes archive (pikes\usa__pikes_peak.nefs)
  python heightfield_info.py uk__scotland_rally_03      a stock location (locations\<name>.nefs)
  python heightfield_info.py path\to\usa__pikes_peak.nefs
  -> prints a summary; writes work\diag\heightfield_<name>.png

Format (loader exe 0x1406b1fd0): 'LAND' u32 1, u32 12, then chunks of tag, u32 12, u32 size, payload:
  HMAP  u32 2, W, H, extent X, extent Z (u32 metres), f32 -centreX, 0, -centreZ, then W*H float16 heights,
        row 0 = north (largest z), column 0 = west.
  ZONE  (not decoded)
  TTYP  64 sprite types x 6 f32 (width, height, u0, v0, u1, v1) = 8 groups of 8 slots; a 0x360 block; names;
        the sheet's texture id at the end (texture from the location's distance_trees.pssg).
  TREE  u32 1, 1, 1024, 1024, then a byte pair per cell: TTYP group (255 = none), density (0 = none). Same extent
        and centre as HMAP, x-major: pair index = xcell * 1024 + (1023 - zcell).
"""
import collections, pathlib, re, struct, sys
import numpy as np
HERE = pathlib.Path(__file__).parent
sys.path[:0] = [str(HERE.parent)]
from build_roadside import Arch, GAME, POC   # noqa: E402
import ego_formats   # noqa: E402


def chunks(h):
    assert h[:4] == b"LAND"
    o, out = 12, {}
    while o + 12 <= len(h):
        tag = h[o:o + 4].decode("latin-1")
        hdr, size = struct.unpack_from("<II", h, o + 4)
        out[tag] = h[o + 12:o + 12 + size]
        o += 12 + size
    return out


def main():
    arg = sys.argv[1]
    path = POC / "pikes" / "usa__pikes_peak.nefs" if arg == "pikes" else \
        pathlib.Path(arg) if arg.endswith(".nefs") else GAME / "locations" / (arg + ".nefs")
    a = Arch(path)
    base = next(x for x in a.items if x.endswith("/landscape.heightfield")).rsplit("/", 1)[0] + "/"
    ch = chunks(a.read(base + "landscape.heightfield"))
    print(path.name, "chunks:", {k: len(v) for k, v in ch.items()})
    ver, W, H, ex, ez = struct.unpack_from("<5I", ch["HMAP"], 0)
    ox, oy, oz = struct.unpack_from("<3f", ch["HMAP"], 20)
    cx, cz = -ox, -oz
    hts = np.frombuffer(ch["HMAP"][32:32 + W * H * 2], "<f2").astype(float)
    print(f"HMAP v{ver} {W} x {H}, extent {ex} x {ez} m, centre ({cx:.1f}, {cz:.1f}), heights {hts.min():.0f}..{hts.max():.0f}")
    if "TTYP" in ch:
        tt = ch["TTYP"]
        sheet = re.findall(rb"([A-Za-z0-9_]+)\x00$", tt)
        print("TTYP sheet:", sheet[0].decode() if sheet else "?", "| names:", [n.decode() for n in re.findall(rb"type_[0-9_]+", tt)])
        for i in range(64):
            w_, h_, u0, v0, u1, v1 = struct.unpack_from("<6f", tt, 24 * i)
            if w_ > 0:
                print(f"   group {i // 8} slot {i % 8}: {w_:.1f} x {h_:.1f} m, uv ({u0:.3f},{v0:.3f})-({u1:.3f},{v1:.3f})")
    if "TREE" not in ch:
        print("no TREE chunk: no painted distant forest")
        return
    tr = ch["TREE"]
    tw, th = struct.unpack_from("<2I", tr, 8)
    g = np.frombuffer(tr[16:16 + tw * th * 2], np.uint8).reshape(tw, th, 2)        # [xcell, 1023 - zcell]
    dens, grp = g[:, ::-1, 1], g[:, ::-1, 0]                                         # [xcell, zcell]
    print(f"TREE {tw} x {th}, cell {ex / tw:.1f} m: painted {(dens > 0).mean():.3f} of the map;",
          "groups", dict(collections.Counter(grp[dens > 0].ravel().tolist()).most_common(4)),
          "density p10/50/90", np.percentile(dens[dens > 0], [10, 50, 90]).round().tolist() if (dens > 0).any() else None)
    from PIL import Image
    img = np.zeros((tw, th, 3), np.uint8)
    img[:, :, 1] = dens
    img[:, :, 0] = np.where(grp == 255, 0, (grp.astype(int) * 70) % 200).astype(np.uint8)
    for r in range(6):
        p = base + f"route_{r}/progress_track.xml"
        if not a.has(p):
            continue
        gates = ego_formats.read_xml(a.read(p)).find("gates")
        road = np.array([[float(v) for v in q.find("crossing").text.split()] for q in gates])[:, [0, 2]]
        xi = np.floor((road[:, 0] - (cx - ex / 2)) / ex * tw).astype(int).clip(0, tw - 1)
        zi = np.floor((road[:, 1] - (cz - ez / 2)) / ez * th).astype(int).clip(0, th - 1)
        img[xi, zi] = (255, 255, 255)
    out = POC / "work" / "diag" / f"heightfield_{path.stem if arg.endswith('.nefs') else arg}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.transpose(img, (1, 0, 2))[::-1]).save(out)
    print("map:", out)


if __name__ == "__main__":
    main()
