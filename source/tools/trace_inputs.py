"""Run a build script in-process and record every file it opens for reading.

Usage: trace_inputs.py OUT.json SCRIPT [ARGS...]

The script runs as `python SCRIPT ARGS` would (sys.argv = [SCRIPT, *ARGS], its folder first on sys.path, run_name
"__main__"). A sys.addaudithook records `open` events in read mode only (no w/a/x/+). OUT.json is written, or merged
with an existing one, as {"reads": [{"path": str, "bytes": int}]}: absolute resolved paths, deduplicated, sorted.
"bytes" is the file size at the time of the read (a merge keeps the latest). Excluded: paths under paths.SRC,
sys.prefix, sys.base_prefix, the SCRIPT itself and OUT.json. OUT.json is also written when the script exits with
SystemExit; the same exit code is then re-raised.
"""
import json
import os
import pathlib
import runpy
import sys

SRC = pathlib.Path(__file__).resolve().parent.parent
if str(SRC) not in sys.path:
    sys.path.append(str(SRC))
import paths  # noqa: E402

_WRITE_FLAGS = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_APPEND | getattr(os, "O_TRUNC", 0)


def _real(p):
    return os.path.normcase(os.path.realpath(p))


def _under(p, root):
    return p == root or p.startswith(root.rstrip("\\/") + os.sep)


def main(argv):
    if len(argv) < 2:
        print("usage: trace_inputs.py OUT.json SCRIPT [ARGS...]")
        return 2
    out = pathlib.Path(argv[0]).resolve()
    script = str(pathlib.Path(argv[1]).resolve())
    skip = [_real(x) for x in (paths.SRC, sys.prefix, sys.base_prefix)]
    skip_exact = {_real(out), _real(script)}
    seen = {}

    def hook(event, args):
        if event != "open":
            return
        path, mode, flags = args[0], args[1], args[2]
        if isinstance(path, int):
            return
        if isinstance(mode, str):
            if any(c in mode for c in "wax+"):
                return
        elif isinstance(flags, int) and flags & _WRITE_FLAGS:
            return
        try:
            rp = os.path.realpath(os.fsdecode(path))
            nc = os.path.normcase(rp)
            if nc in skip_exact or any(_under(nc, s) for s in skip) or not os.path.isfile(rp):
                return
            seen[rp] = os.path.getsize(rp)
        except (OSError, ValueError, TypeError):
            return

    code = 0
    sys.argv = [script] + list(argv[2:])
    sys.path.insert(0, str(pathlib.Path(script).parent))
    sys.addaudithook(hook)
    try:
        runpy.run_path(script, run_name="__main__")
    except SystemExit as e:
        code = e.code
    finally:
        merged = {}
        try:
            for r in json.loads(out.read_text(encoding="utf-8")).get("reads", []):
                merged[r["path"]] = r["bytes"]
        except (OSError, ValueError, AttributeError, KeyError, TypeError):
            pass
        merged.update(seen)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps({"reads": [{"path": p, "bytes": merged[p]} for p in sorted(merged)]}, indent=1),
                       encoding="utf-8")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
