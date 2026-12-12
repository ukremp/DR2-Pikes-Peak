"""Builds the gravel copies of the Pikes stage's files into ROOT/work/gravel/ (gravel.py says what each one is).
build_data_archive.py packs them into pikes_frontend.nefs under tracks/locations/usa/pikes_peak/gravel/, where the
plugin (E15) points the game during gravel runs. The stage archive itself is only read.

  python build_gravel.py [STAGE_ARCHIVE]     (default: ROOT/pikes/usa__pikes_peak.nefs; build_all.py passes the
                                              one its stage step has just built)
Writes ROOT/work/gravel/build-report.json: {"files": {archive path: SHA-256}, "codes": {route: {code: slots}}}.
Never writes game files.
"""
import hashlib, json, os, pathlib, shutil, sys
HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import nefs_read   # noqa: E402
import gravel   # noqa: E402

import paths   # noqa: E402
POC = paths.ROOT
OUT = POC / "work" / "gravel"
STAGE = POC / "pikes" / "usa__pikes_peak.nefs"


def main(argv=None, out=OUT):
    argv = sys.argv[1:] if argv is None else argv
    out = pathlib.Path(out)
    arch = nefs_read.Archive(pathlib.Path(argv[0]) if argv else STAGE)
    items = {it["path"]: it for it in arch.items() if not it["is_dir"]}
    files, codes = {}, {}
    for rel in gravel.REDIRECTED:
        data, counts = gravel.remap_jpk(arch.read(items[gravel.STAGE_PREFIX + rel]), gravel.ROAD_CODES)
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
    report = {"files": {p: hashlib.sha256(d).hexdigest() for p, d in sorted(files.items())}, "codes": codes}
    (out / "build-report.json").write_text(json.dumps(report, indent=2))
    print(len(files), "gravel files;", json.dumps(codes["route_0"]))


if __name__ == "__main__":
    main()
