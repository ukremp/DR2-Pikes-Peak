"""Read-only: extracts named files (or prefixes ending in *) from DR2's game.nefs and exe-headed archives into
_pikes_peak_poc/work/dr2files as <volume>__<path with / -> __>. Never writes game files.

A development tool: the files the build needs are entries of source/inputs.json (method exe_nefs), extracted by
extract_inputs.py; this is extract_inputs.get_dr2.

  python get_dr2.py PATH [PATH ...]
"""
import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import paths
import extract_inputs

if __name__ == "__main__":
    for p in extract_inputs.get_dr2(paths.DR2, paths.ROOT / "work" / "dr2files", sys.argv[1:]):
        print(p.name, p.stat().st_size)
