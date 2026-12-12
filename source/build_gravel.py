"""Builds the gravel surface's files (gravel.py says what each one is). The stage archive itself is only read.

  collision   ROOT/work/gravel/tracks/locations/usa/pikes_peak/gravel/route_N/track.jpk (gravel codes and road
              bumps, gravel.py); build_data_archive.py packs
              them into pikes_frontend.nefs, and the plugin (E15) opens them instead of the stage's on gravel runs.
  road look   ROOT/pikes/usa__pikes_peak_gravel.nefs, an overlay holding the gravel tracksplit.pssg (gravel textures,
              asphalt decals hidden, verge edges filled) and every route_N/routesplit.pssg, all at the stage's own
              paths and with stock DR2's road rain bytes; the plugin mounts it on top of the stage archive for gravel runs only.

  python build_gravel.py [STAGE_ARCHIVE]     (default: ROOT/pikes/usa__pikes_peak.nefs; build_all.py passes the
                                              one its stage step has just built)
Reads ROOT/work/gravel_src/dr1_gravel_tracksplit.pssg (extract_inputs.py: DiRT Rally's pikes_peak_historic_02).
Writes ROOT/work/gravel/build-report.json: {"files": {archive path: SHA-256}, "codes": {route: {code: slots}},
"textures": {stage id: DR1 gravel id}, "overlay_sha256": SHA-256}. Never writes game files.
"""
import hashlib, json, os, pathlib, shutil, struct, sys
HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import nefs_read, nefs_write   # noqa: E402
import ptree   # noqa: E402
import gravel   # noqa: E402

import paths   # noqa: E402
POC = paths.ROOT
OUT = POC / "work" / "gravel"
STAGE = POC / "pikes" / "usa__pikes_peak.nefs"
SRC = POC / "work" / "gravel_src" / "dr1_gravel_tracksplit.pssg"
OVERLAY_NAME = "usa__pikes_peak_gravel.nefs"
OVERLAY = POC / "pikes" / OVERLAY_NAME


def stage_routes(arch):
    """The gates of every route's progress_track.xml in the stage archive (the road the bumps go on)."""
    items = {it["path"]: it for it in arch.items() if not it["is_dir"]}
    xmls = [arch.read(items[p]) for p in sorted(items)
            if p.startswith(gravel.STAGE_PREFIX + "route_") and p.endswith("/progress_track.xml")]
    return gravel.route_gates(xmls)


def write_overlay(path, files, head):
    """nefs_write with the stage archive's key; written under its final name (the header names its own volume)."""
    path = pathlib.Path(path)
    tmp = path.parent / "tmp" / path.name
    tmp.parent.mkdir(parents=True, exist_ok=True)
    nefs_write.write(tmp, files, key_hex=head[0x24:0x64], user_tail=head[0x70:0x80])
    back = nefs_read.Archive(tmp)
    got = {it["path"]: back.read(it) for it in back.items() if not it["is_dir"]}
    assert got == files
    assert back.name(struct.unpack_from("<QII", back.h, back.p5)[1]) == path.name
    os.replace(tmp, path)
    tmp.parent.rmdir()


def main(argv=None, out=OUT, src=SRC, overlay=OVERLAY):
    argv = sys.argv[1:] if argv is None else argv
    out = pathlib.Path(out)
    stage = pathlib.Path(argv[0]) if argv else STAGE
    arch = nefs_read.Archive(stage)
    items = {it["path"]: it for it in arch.items() if not it["is_dir"]}
    files, codes, bumped = {}, {}, {}
    routes = stage_routes(arch)
    for rel in gravel.REDIRECTED:
        data, counts = gravel.remap_jpk(arch.read(items[gravel.STAGE_PREFIX + rel]), gravel.ROAD_CODES)
        data, bumped[rel.split("/")[0]] = gravel.bump_jpk(data, routes)
        files[gravel.GRAVEL_PREFIX + rel] = data
        codes[rel.split("/")[0]] = {k.decode(): v for k, v in sorted(counts.items())}
    if (out / "tracks").exists():
        shutil.rmtree(out / "tracks")
    for p, data in files.items():
        t = out / p
        t.parent.mkdir(parents=True, exist_ok=True)
        tmp = t.with_name(t.name + ".part")
        tmp.write_bytes(data)
        os.replace(tmp, t)
    report = {"files": {p: hashlib.sha256(d).hexdigest() for p, d in sorted(files.items())}, "codes": codes,
              "bumped_vertices": bumped}
    if src is not None:
        root, schema = ptree.parse(arch.read(items[gravel.STAGE_PREFIX + "tracksplit.pssg"]))
        dr1 = ptree.parse(pathlib.Path(src).read_bytes())[0]
        stats = gravel.substitute(root, dr1)
        stats["decals hidden"] = gravel.hide_decals(root)
        stats["verge edges filled"] = gravel.fill_verges(root)
        stats["road vertices rained on"] = gravel.road_rain(root)
        report["textures"] = dict(gravel.texture_map({t.s("id") for t in root.of("TEXTURE")},
                                                     {t.s("id") for t in dr1.of("TEXTURE")}))
        tracksplit = ptree.serialize(root, schema)
        del root, dr1
        with open(stage, "rb") as f:
            head = f.read(0x80)
        layers = {gravel.STAGE_PREFIX + "tracksplit.pssg": tracksplit}
        for p in sorted(p for p in items if p.startswith(gravel.STAGE_PREFIX) and p.endswith("/routesplit.pssg")):
            r, sch = ptree.parse(arch.read(items[p]))      # each route's road meshes carry their own materials
            stats["road vertices rained on"] += gravel.road_rain(r)
            layers[p] = ptree.serialize(r, sch)
            del r
        write_overlay(overlay, layers, head)
        report["overlay_sha256"] = hashlib.sha256(pathlib.Path(overlay).read_bytes()).hexdigest()
        print("overlay", pathlib.Path(overlay).name, dict(stats))
    out.mkdir(parents=True, exist_ok=True)
    (out / "build-report.json").write_text(json.dumps(report, indent=2))
    print(len(files), "gravel files;", json.dumps(codes["route_0"]))


if __name__ == "__main__":
    main()
