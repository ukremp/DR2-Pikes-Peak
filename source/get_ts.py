import sys, pathlib
HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import dr1nefs as d
want = set(sys.argv[1:])
seen = set()
for it in d.items():
    n = it["path"].rsplit("/", 1)[-1]
    if n in want and n not in seen:
        seen.add(n); b = d.extract(it)
        (HERE / "dr1ts" / n).write_bytes(b)
        print(n, len(b), b[:96].hex(" "))
