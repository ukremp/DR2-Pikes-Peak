"""Read-only: extract named DR1 game.bin files into _pikes_peak_poc/work/dr1ts."""
import sys, pathlib
HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import dr1nefs as d
import paths
OUT = paths.ROOT / "work" / "dr1ts"; OUT.mkdir(parents=True, exist_ok=True)
want = set(sys.argv[1:]); seen = set()
for it in d.items():
    if it["path"] in want and it["path"] not in seen:
        seen.add(it["path"]); b = d.extract(it); (OUT / it["path"].replace("/", "__")).write_bytes(b); print(it["path"], len(b))
