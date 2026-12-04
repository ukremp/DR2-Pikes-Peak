"""Builds ROOT/pikes/base/usa__pikes_peak.nefs: the Pikes Peak archive as its own location "pikes_peak" (base stage
step 4, build_base.py), and its manifest usa__pikes_peak.json next to it.

  python build_pikes_location.py [SRC OUT]

Source (default ROOT/work/base/output/usa__usa_rally_01.nefs, pack.py's output: New England's slots with Pikes
content; historically pikes/usa__usa_rally_01.nefs, build I). Every file is copied with
  tracks/locations/usa/usa_rally_01/...      -> tracks/locations/usa/pikes_peak/...
  locations/mounted/usa__usa_rally_01         -> locations/mounted/usa__pikes_peak
  route_N/usa_rally_01_codriver_1_pro_N_...   -> route_N/pikes_peak_codriver_1_pro_N_...
and audio_dataset.xml's bank paths moved to the new folder. Bank file names stay (their Wwise ids are
name-based). A full scan found the location id in no other file contents. Never writes game files.
"""
import hashlib, json, pathlib, sys, time
HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import nefs_read, nefs_write   # noqa: E402

import paths   # noqa: E402
OLD, NEW = "usa_rally_01", "pikes_peak"


def default_paths(root):
    """(source, output) under ROOT: pack.py's New England archive, the base stage archive."""
    return (root / "work" / "base" / "output" / "usa__usa_rally_01.nefs",
            root / "pikes" / "base" / "usa__pikes_peak.nefs")


def rename(p):
    q = p.replace(f"tracks/locations/usa/{OLD}/", f"tracks/locations/usa/{NEW}/")
    q = q.replace(f"locations/mounted/usa__{OLD}", f"locations/mounted/usa__{NEW}")
    q = q.replace(f"/{OLD}_codriver_", f"/{NEW}_codriver_")
    return q


def main(argv):
    if argv and len(argv) != 2:
        raise SystemExit("usage: build_pikes_location.py [SRC OUT]")
    src, out = (pathlib.Path(argv[0]), pathlib.Path(argv[1])) if argv else default_paths(paths.ROOT)
    out.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    a = nefs_read.Archive(src)
    files, renamed, edited = {}, [], []
    fh = a.path.open("rb")
    for it in a.items():
        if it["is_dir"]:
            continue
        p = rename(it["path"])
        if p != it["path"]:
            renamed.append((it["path"], p))
        if p.endswith("/audio_dataset.xml"):
            d = a.read(it, fh)
            d2 = d.replace(f"tracks/locations/usa/{OLD}/banks/".encode(), f"tracks/locations/usa/{NEW}/banks/".encode())
            assert d2 != d and d2.count(OLD.encode()) == 3, d2.count(OLD.encode())   # bank file names only
            files[p] = d2; edited.append(p)
        else:
            files[p] = nefs_write.Lazy(it["size"], (lambda it=it: a.read(it, fh)))
    assert not any(f"/{OLD}/" in p for p in files), "a path still uses the old folder"
    with src.open("rb") as f:
        head = f.read(0x80)
    info = nefs_write.write(out, files, key_hex=head[0x24:0x64], user_tail=head[0x70:0x80])
    fh.close()
    # verify: every file reads back equal (content-edited ones compared against the edit)
    b = nefs_read.Archive(out)
    src_items = {rename(it["path"]): it for it in a.items() if not it["is_dir"]}
    with b.path.open("rb") as fb, a.path.open("rb") as fa:
        n = 0
        for it in b.items():
            if it["is_dir"]:
                continue
            got = b.read(it, fb)
            want = files[it["path"]] if it["path"] in edited else a.read(src_items[it["path"]], fa)
            assert hashlib.sha256(got).digest() == hashlib.sha256(want).digest(), it["path"]
            n += 1
    assert n == len(files)
    rep = dict(info, files=n, renamed=len(renamed), edited=edited, seconds=round(time.time() - t0),
               sha256=hashlib.sha256(out.read_bytes()).hexdigest() if out.stat().st_size < 0 else None)
    out.with_suffix(".json").write_text(json.dumps(dict(rep, renamed_examples=renamed[:20]), indent=2))
    print(json.dumps(rep, indent=2))


if __name__ == "__main__":
    main(sys.argv[1:])
