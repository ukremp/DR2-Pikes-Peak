"""Compare two nefs archives by the extracted content of every entry (not by the packed bytes).

file_hashes(archive) -> {path: sha256 hex of the extracted bytes}; directories hash as empty content.
diff(a, b) -> {"only_a": [...], "only_b": [...], "changed": [...], "same": int} (path lists sorted).
CLI: nefs_diff.py A B prints the summary and exits 0 only when the archives are identical.
"""
import hashlib
import pathlib
import sys

SRC = pathlib.Path(__file__).resolve().parent.parent
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
import nefs_read  # noqa: E402


def file_hashes(archive):
    a = nefs_read.Archive(archive)
    out = {}
    with a.path.open("rb") as f:
        for it in a.items():
            data = b"" if it["is_dir"] else a.read(it, f)
            out[it["path"]] = hashlib.sha256(data).hexdigest()
    return out


def diff(a, b):
    ha, hb = file_hashes(a), file_hashes(b)
    return {
        "only_a": sorted(set(ha) - set(hb)),
        "only_b": sorted(set(hb) - set(ha)),
        "changed": sorted(p for p in set(ha) & set(hb) if ha[p] != hb[p]),
        "same": sum(1 for p in set(ha) & set(hb) if ha[p] == hb[p]),
    }


def main(argv):
    if len(argv) != 2:
        print("usage: nefs_diff.py A B")
        return 2
    d = diff(pathlib.Path(argv[0]), pathlib.Path(argv[1]))
    print("same: %d, changed: %d, only in A: %d, only in B: %d"
          % (d["same"], len(d["changed"]), len(d["only_a"]), len(d["only_b"])))
    for key in ("changed", "only_a", "only_b"):
        for p in d[key]:
            print("  %s: %s" % (key, p))
    return 0 if not (d["changed"] or d["only_a"] or d["only_b"]) else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
