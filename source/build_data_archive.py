"""Builds _pikes_peak_poc/pikes_frontend.nefs, the archive the plugin mounts after game_1.dat (last mount wins):
  catalogues/base.ctpk                     work/catalogue/base.ctpk (build_catalogue.py: pikes_peak location,
                                           region and routes)
  frontend/...                             work/frontend_assets/frontend/** (build_frontend_assets.py: both
                                           location bundles with the Pikes pictures, loading screens, maps)
  tracks/locations/usa/pikes_peak/gravel/... work/gravel/tracks/** (build_gravel.py: the files gravel runs load)
The header key and user bytes come from the Pikes stage archive:

  python build_data_archive.py [STAGE_ARCHIVE]     (default: ROOT/pikes/usa__pikes_peak.nefs; build_all.py
                                                    passes the one its stage step has just built)
Never writes game files.
"""
import hashlib, json, os, pathlib, struct, sys
HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import nefs_read, nefs_write   # noqa: E402

import paths   # noqa: E402
POC = paths.ROOT
OUT = POC / "pikes_frontend.nefs"
ASSETS = POC / "work" / "frontend_assets"
CATALOGUE = POC / "work" / "catalogue" / "base.ctpk"
GRAVEL = POC / "work" / "gravel"
KEY_SOURCE = POC / "pikes" / "usa__pikes_peak.nefs"      # any plain archive: header key and user bytes


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    with open(pathlib.Path(argv[0]) if argv else KEY_SOURCE, "rb") as f:
        head = f.read(0x80)
    files = {"catalogues/base.ctpk": CATALOGUE.read_bytes()}
    for p in sorted((ASSETS / "frontend").rglob("*")):
        if p.is_file():
            files[p.relative_to(ASSETS).as_posix()] = p.read_bytes()
    for p in sorted((GRAVEL / "tracks").rglob("*")):
        if p.is_file():
            files[p.relative_to(GRAVEL).as_posix()] = p.read_bytes()
    tmp = POC / "work" / "tmp" / OUT.name                    # final file name: the header names its own volume
    tmp.parent.mkdir(parents=True, exist_ok=True)
    info = nefs_write.write(tmp, files, key_hex=head[0x24:0x64], user_tail=head[0x70:0x80])
    back = nefs_read.Archive(tmp)
    got = {it["path"]: back.read(it) for it in back.items() if not it["is_dir"]}
    assert got == files
    assert back.name(struct.unpack_from("<QII", back.h, back.p5)[1]) == OUT.name
    os.replace(tmp, OUT)
    info.update(files={p: hashlib.sha256(d).hexdigest() for p, d in files.items()},
                archive_sha256=hashlib.sha256(OUT.read_bytes()).hexdigest())
    (POC / "pikes_frontend.json").write_text(json.dumps(info, indent=2))
    print(json.dumps({k: v for k, v in info.items() if k != "files"}, indent=2), len(files), "files")


if __name__ == "__main__":
    main()
