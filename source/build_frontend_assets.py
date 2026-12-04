"""Builds the Pikes Peak frontend assets in work/frontend_assets/ (packed by build_data_archive.py):

bundles (copies of the live game_1.dat bundles with textures added, each cloned from a stock texture):
  b_nonpersistent.pssg                  + tile_image_hillclimb (560x272), the Freeplay HILLCLIMB tile
  b_locations_nonpersistent_patch.pssg  + 16 sidebar pictures pikes_peak_route_{0,2,4,6}_{day_dry,...}  (560x272)
                                        + pikes_peak_route_{0,2,3,4}_l  stage list pictures            (560x272)
                                        + s_pikes_peak (560x272), s_pikes_peak_l (608x400) location pictures
  b_locations_persistent_patch.pssg     + pikes_peak_route_{0,2,3,4}_s (352x240), panel_pikes_peak (352x240)
streamed textures (TPK, header copied from New England's):
  loading/pikes_peak_route_N.tpk         loading screen, 2304x1296 BC1, a DR1 Pikes Peak background
  loading/pikes_peak_route_N_spline.tpk  loading-screen route overlay, 1344x992 BC1: R = route line,
                                         G = wide band, bright at the start fading towards the finish
  splines/pikes_peak_route_N_sa.tpk      small map, 368x176 BC7: white route line + New England's start
                                         and finish icons
Route N = the pikes_peak route folder (route_0/2/3/4 = Full Course, Sector 1/2/3). Maps are drawn north-up
from route_N/track_spline.xml in the Pikes stage archive. DR1 pictures: art_dr1/*.png. Never writes game files.

  python build_frontend_assets.py [STAGE_ARCHIVE]     (default: ROOT/pikes/usa__pikes_peak.nefs; build_all.py
                                                       passes the one its stage step has just built)
"""
import hashlib, json, pathlib, re, struct, sys
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import bc7enc, nefs_read, pssg_inject   # noqa: E402

import paths   # noqa: E402
POC = paths.ROOT
ART = POC / "art_dr1"
DR2F = POC / "work" / "dr2files"
OUT = POC / "work" / "frontend_assets"
PIKES = POC / "pikes" / "usa__pikes_peak.nefs"
ROUTES = {"route_0": 0, "route_2": 2, "route_3": 4, "route_4": 6}           # pikes_peak folder -> DR1 route number
LOADING_BG = {"route_0": "pikes_peak.fmt77.png", "route_2": "pikes_peak_2.fmt77.png",
              "route_3": "pikes_peak_hist.fmt77.png", "route_4": "pikes_peak.fmt77.png"}
CONDITIONS = ("day_dry", "day_alt_dry", "wet_wet", "wet_heavy_rain")


def rgba(im):
    a = np.asarray(im.convert("RGBA")).copy(); return a


def fit(im, w, h):
    """Crop to the target aspect (centre) and resize."""
    sw, sh = im.size
    if sw / sh > w / h:
        nw = round(sh * w / h); im = im.crop(((sw - nw) // 2, 0, (sw - nw) // 2 + nw, sh))
    else:
        nh = round(sw * h / w); im = im.crop((0, (sh - nh) // 2, sw, (sh - nh) // 2 + nh))
    return im.resize((w, h), Image.LANCZOS)


def squeeze(im, w, h):
    return im.resize((w, h), Image.LANCZOS)


def bc7(im):
    a = rgba(im); a[..., 3] = 255 if a.shape[2] == 4 and im.mode != "RGBA" else a[..., 3]
    return bc7enc.encode(a)


def spline_points(arch, route):
    it = next(i for i in arch.items() if i["path"].endswith(f"pikes_peak/{route}/track_spline.xml"))
    x = arch.read(it).decode().split("</CentralSplineOriginal>")[0]
    pts = np.array([(float(m.group(1)), float(m.group(2))) for m in
                    re.finditer(r'<cp posX="([-0-9.]+)" posY="[-0-9.]+" posZ="([-0-9.]+)"', x)])
    return pts[:, 0], -pts[:, 1]                                       # x right, -z up (north-up)


def place(u, v, w, h, margin):
    s = min((w - 2 * margin) / (u.max() - u.min()), (h - 2 * margin) / (v.max() - v.min()))
    ox = (w - (u.max() - u.min()) * s) / 2; oy = (h - (v.max() - v.min()) * s) / 2
    return (u - u.min()) * s + ox, (v.max() - v) * s + oy


def loading_overlay(u, v):
    W, H, SS = 1344, 992, 2
    X, Y = place(u, v, W * SS, H * SS, 150 * SS)
    pts = list(zip(X, Y))
    red = Image.new("L", (W * SS, H * SS)); ImageDraw.Draw(red).line(pts, fill=255, width=3 * SS, joint="curve")
    green = Image.new("L", (W * SS, H * SS)); d = ImageDraw.Draw(green)
    n = len(pts)
    for k in range(n - 1):                                       # bright at the start, fading towards the finish
        g = int(round(255 - (255 - 25) * k / (n - 2)))
        d.line([pts[k], pts[k + 1]], fill=g, width=16 * SS)
    for (px, py), g in ((pts[0], 255), (pts[-1], 25)):
        d.ellipse([px - 8 * SS, py - 8 * SS, px + 8 * SS, py + 8 * SS], fill=g)
    red = red.resize((W, H), Image.LANCZOS); green = green.resize((W, H), Image.LANCZOS)
    a = np.zeros((H, W, 4), np.uint8); a[..., 0] = np.asarray(red); a[..., 1] = np.asarray(green); a[..., 3] = 255
    return a


def small_map(u, v, icons):
    W, H, SS = 368, 176, 4
    X, Y = place(u, v, W * SS, H * SS, 16 * SS)
    line = Image.new("L", (W * SS, H * SS)); ImageDraw.Draw(line).line(list(zip(X, Y)), fill=255, width=2 * SS, joint="curve")
    line = line.resize((W, H), Image.LANCZOS)
    a = np.zeros((H, W, 4), np.uint8); a[..., :3] = 255; a[..., 3] = np.asarray(line)
    im = Image.fromarray(a, "RGBA")
    for icon, (px, py) in ((icons["start"], (X[0] / SS, Y[0] / SS)), (icons["finish"], (X[-1] / SS, Y[-1] / SS))):
        w, h = icon.size
        im.alpha_composite(icon, (int(round(px - w / 2)), int(round(py - h))))   # icon sits above its end point
    return np.asarray(im)


def stock_icons():
    """Start (marker) and finish (checkered) icons cut from New England's route_2 small map."""
    b = (DR2F / "game.dat__frontend__streamed_textures__splines__usa_rally_01_route_2_sa.tpk").read_bytes()
    import io
    hdr = struct.pack("<4sIIIIIII44x", b"DDS ", 124, 0x1007 | 0x80000, 176, 368, 64768, 0, 1)
    pf = struct.pack("<II4sIIIII", 32, 4, b"DX10", 0, 0, 0, 0, 0); caps = struct.pack("<IIIII", 0x1000, 0, 0, 0, 0)
    dx = struct.pack("<IIIII", 98, 3, 0, 1, 0)
    im = Image.open(io.BytesIO(hdr + pf + caps + dx + b[0x80:0x80 + 64768])).convert("RGBA")
    a = np.asarray(im)
    # icons are the two solid blobs: alpha after removing thin lines (erode)
    mask = Image.fromarray(((a[..., 3] > 200) * 255).astype(np.uint8)).filter(ImageFilter.MinFilter(5))
    m = np.asarray(mask) > 0
    from collections import deque
    seen = np.zeros_like(m); blobs = []
    for y0, x0 in zip(*np.nonzero(m)):
        if seen[y0, x0]: continue
        q = deque([(y0, x0)]); seen[y0, x0] = 1; pix = []
        while q:
            y, x = q.popleft(); pix.append((y, x))
            for dy, dx_ in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                yy, xx = y + dy, x + dx_
                if 0 <= yy < m.shape[0] and 0 <= xx < m.shape[1] and m[yy, xx] and not seen[yy, xx]:
                    seen[yy, xx] = 1; q.append((yy, xx))
        blobs.append(pix)
    blobs = sorted(blobs, key=len, reverse=True)[:2]
    boxes = []
    for pix in blobs:
        ys = [p[0] for p in pix]; xs = [p[1] for p in pix]
        boxes.append((int(min(xs)) - 3, int(min(ys)) - 3, int(max(xs)) + 4, int(max(ys)) + 4))
    # the finish (checkered) icon is the left one on New England's map, the start marker the right one
    boxes.sort(key=lambda bx: bx[0])
    finish = im.crop(boxes[0]); start = im.crop(boxes[1])
    return dict(start=start, finish=finish, boxes=boxes)


def tpk(template_file, name, data):
    t = (DR2F / template_file).read_bytes()
    size = struct.unpack_from("<I", t, 0x38)[0]
    assert len(data) == size, (name, len(data), size)
    h = bytearray(t[:0x80]); h[0x44:0x80] = bytes(0x3c); h[0x44:0x44 + len(name)] = name.encode()
    return bytes(h) + data + t[0x80 + size:]


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    arch = nefs_read.Archive(pathlib.Path(argv[0]) if argv else PIKES)
    OUT.mkdir(parents=True, exist_ok=True)
    icons = stock_icons()
    files, report = {}, {}
    np_live = (DR2F / "game_1.dat__frontend__bundles__b_locations_nonpersistent_patch.pssg").read_bytes()
    pp_live = (DR2F / "game_1.dat__frontend__bundles__b_locations_persistent_patch.pssg").read_bytes()
    sidebar, route_l, route_s = [], [], []
    for folder, dr1 in ROUTES.items():
        for c in CONDITIONS:
            sidebar.append((f"pikes_peak_route_{dr1}_{c}", bc7(squeeze(Image.open(ART / f"ri_pikes_peak_route_{dr1}_{c}.fmt71.png"), 560, 272))))
        day = Image.open(ART / f"ri_pikes_peak_route_{dr1}_day_dry.fmt71.png")
        route_l.append((f"pikes_peak_{folder}_l", bc7(squeeze(day, 560, 272))))
        route_s.append((f"pikes_peak_{folder}_s", bc7(squeeze(day, 352, 240))))
    summit = Image.open(ART / "pikes_peak.fmt77.png")
    np_new = pssg_inject.inject(np_live, "s_twin_peaks", sidebar + route_l + [("s_pikes_peak", bc7(fit(summit, 560, 272)))])
    np_new = pssg_inject.inject(np_new, "s_twin_peaks_l", [("s_pikes_peak_l", bc7(fit(summit, 608, 400)))])
    pp_new = pssg_inject.inject(pp_live, "twin_peaks_route_0_s", route_s + [("panel_pikes_peak", bc7(fit(summit, 352, 240)))])
    files["frontend/bundles/b_locations_nonpersistent_patch.pssg"] = np_new
    # HILLCLIMB tile picture: art_dr2/tile_hillclimb.png (DR2's events_bg_t2_groupb_4wd_masters, Audi Sport quattro
    # S1 E2, cropped to the tile's 560x272), cloned from the Clubs tile picture into the main menu bundle
    menu_live = (DR2F / "game_1.dat__frontend__bundles__b_nonpersistent.pssg").read_bytes()
    tile = Image.open(POC / "art_dr2" / "tile_hillclimb.png").convert("RGB")
    assert tile.size == (560, 272)
    files["frontend/bundles/b_nonpersistent.pssg"] = pssg_inject.inject(menu_live, "tile_image_clubs",
                                                                        [("tile_image_hillclimb", bc7(tile))])
    files["frontend/bundles/b_locations_persistent_patch.pssg"] = pp_new
    previews = []
    for folder in ROUTES:
        u, v = spline_points(arch, folder)
        bg = fit(Image.open(ART / LOADING_BG[folder]), 2304, 1296)
        files[f"frontend/streamed_textures/loading/pikes_peak_{folder}.tpk"] = tpk(
            "game.dat__frontend__streamed_textures__loading__usa_rally_01_route_2.tpk", f"pikes_peak_{folder}",
            bc7enc.encode_bc1(rgba(bg)))
        ov = loading_overlay(u, v)
        files[f"frontend/streamed_textures/loading/pikes_peak_{folder}_spline.tpk"] = tpk(
            "game.dat__frontend__streamed_textures__loading__usa_rally_01_route_2_spline.tpk", f"pikes_peak_{folder}_spline",
            bc7enc.encode_bc1(ov))
        sm = small_map(u, v, icons)
        files[f"frontend/streamed_textures/splines/pikes_peak_{folder}_sa.tpk"] = tpk(
            "game.dat__frontend__streamed_textures__splines__usa_rally_01_route_2_sa.tpk", f"pikes_peak_{folder}_sa",
            bc7enc.encode(sm))
        previews.append((bg, ov, sm))
        report[folder] = dict(points=len(u), loading_bg=LOADING_BG[folder])
    # previews for checking by eye
    sheet = Image.new("RGB", (1152 + 672 + 368, 648 * len(previews)), (30, 30, 30))
    for k, (bg, ov, sm) in enumerate(previews):
        sheet.paste(bg.resize((1152, 648)), (0, 648 * k))
        sheet.paste(Image.fromarray(ov[..., :3]).resize((672, 496)), (1152, 648 * k))
        smi = Image.fromarray(sm, "RGBA"); back = Image.new("RGBA", smi.size, (70, 70, 70, 255)); back.alpha_composite(smi)
        sheet.paste(back.convert("RGB"), (1152 + 672, 648 * k))
    sheet.save(OUT / "preview.png")
    for p, d in files.items():
        t = OUT / p; t.parent.mkdir(parents=True, exist_ok=True); t.write_bytes(d)
    (OUT / "manifest.json").write_text(json.dumps({p: hashlib.sha256(d).hexdigest() for p, d in files.items()}, indent=2))
    print(json.dumps(dict(report, icons=icons["boxes"], files=len(files)), indent=2))


if __name__ == "__main__":
    main()
