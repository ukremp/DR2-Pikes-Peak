"""Builds a test copy of the Pikes location archive with some files replaced.

  python build_pikes_variant.py SRC.nefs OUT.nefs archive/path=local/file [...]

Every file of SRC is copied unchanged except the ones named on the command line, which are read from the given
local files (each must already exist in SRC). Reads back and checks every file. Never writes game files.
"""
import hashlib, json, pathlib, sys, time
HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import nefs_read, nefs_write   # noqa: E402


def main():
    src, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
    assert src.resolve() != out.resolve()
    # the header names its own volume (= file name) and the game refuses to mount a renamed archive, so a test copy
    # must be written under its final name, in a folder of its own (e.g. pikes/grass1/usa__pikes_peak.nefs)
    assert out.name == "usa__pikes_peak.nefs", "write test archives as <folder>/usa__pikes_peak.nefs"
    out.parent.mkdir(parents=True, exist_ok=True)
    repl, new = {}, {}
    for arg in sys.argv[3:]:
        k, v = arg.split("=", 1)
        if k.startswith("+"):                 # +archive/path=local/file adds a file SRC does not have
            new[k[1:]] = pathlib.Path(v).read_bytes()
        else:
            repl[k] = pathlib.Path(v).read_bytes()
    t0 = time.time()
    a = nefs_read.Archive(src)
    fh = a.path.open("rb")
    files, seen = {}, set()
    for it in a.items():
        if it["is_dir"]:
            continue
        p = it["path"]
        if p in repl:
            files[p] = repl[p]; seen.add(p)
        else:
            files[p] = nefs_write.Lazy(it["size"], (lambda it=it: a.read(it, fh)))
    missing = set(repl) - seen
    assert not missing, f"not in source archive: {missing}"
    clash = set(new) & set(files)
    assert not clash, f"already in source archive (replace it instead): {clash}"
    files.update(new)
    head = src.open("rb").read(0x80)
    info = nefs_write.write(out, files, key_hex=head[0x24:0x64], user_tail=head[0x70:0x80])
    fh.close()
    b = nefs_read.Archive(out)
    src_items = {it["path"]: it for it in a.items() if not it["is_dir"]}
    n = 0
    with b.path.open("rb") as fb, a.path.open("rb") as fa:
        for it in b.items():
            if it["is_dir"]:
                continue
            got = b.read(it, fb)
            want = (repl[it["path"]] if it["path"] in repl else new[it["path"]] if it["path"] in new
                    else a.read(src_items[it["path"]], fa))
            assert hashlib.sha256(got).digest() == hashlib.sha256(want).digest(), it["path"]
            n += 1
    assert n == len(files)
    rep = dict(info, files=n, replaced={k: len(v) for k, v in repl.items()}, added={k: len(v) for k, v in new.items()},
               seconds=round(time.time() - t0))
    out.with_suffix(".json").write_text(json.dumps(rep, indent=2))
    print(json.dumps(rep, indent=2))


if __name__ == "__main__":
    main()
