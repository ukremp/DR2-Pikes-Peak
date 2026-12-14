"""Writes Pikes' road files with stock DR2 road rain (rain.py): tracksplit.pssg and every route_N/routesplit.pssg.

  python build_rain.py ARCHIVE OUT_DIR

Reads them from ARCHIVE (rebuild_pikes' trees stage archive) and writes OUT_DIR/tracksplit.pssg and
OUT_DIR/route_N/routesplit.pssg (paths inside the location; OUT_DIR is emptied first). rebuild_pikes.stage_objects puts
them into the finished stage archive. Never writes game files.
"""
import os, pathlib, shutil, sys
HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import nefs_read   # noqa: E402
import ptree   # noqa: E402
import rain   # noqa: E402

PREFIX = "tracks/locations/usa/pikes_peak/"


def road_files(arch):
    """The location's tracksplit.pssg and route_N/routesplit.pssg paths, sorted."""
    return sorted(i["path"] for i in arch.items() if not i["is_dir"] and i["path"].startswith(PREFIX)
                  and (i["path"] == PREFIX + "tracksplit.pssg" or i["path"].endswith("/routesplit.pssg")))


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    arch, out = nefs_read.Archive(argv[0]), pathlib.Path(argv[1])
    if out.exists():
        shutil.rmtree(out)
    items = {i["path"]: i for i in arch.items()}
    total = 0
    for p in road_files(arch):
        root, schema = ptree.parse(arch.read(items[p]))
        n = rain.road_rain(root)
        assert n > 0, "no road meshes in " + p
        total += n
        t = out / p[len(PREFIX):]
        t.parent.mkdir(parents=True, exist_ok=True)
        tmp = t.with_name(t.name + ".part")
        tmp.write_bytes(ptree.serialize(root, schema))
        os.replace(tmp, t)
        del root
    print(len(road_files(arch)), "road files,", total, "road vertices with stock DR2 rain")


if __name__ == "__main__":
    main()
