"""Where things are: the game folders (read only) and the output root (everything the build writes).

Precedence for each value: environment variable (PIKES_DR1, PIKES_DR2, PIKES_ROOT), then paths.local.json next to
this folder ({"dr1": ..., "dr2": ..., "root": ...}), then ROOT = the project folder (SRC.parent).
DR1 / DR2 / ROOT are looked up on first use (module attributes), so importing this module never fails.
"""
import json
import os
import pathlib
import subprocess
import sys

SRC = pathlib.Path(__file__).resolve().parent
VENDOR = SRC / "vendor"
LOCAL_FILE = SRC.parent / "paths.local.json"

if str(VENDOR) not in sys.path:
    sys.path.append(str(VENDOR))

_MISSING = {
    "DR1": "DiRT Rally folder not set: set PIKES_DR1 or paths.local.json",
    "DR2": "DiRT Rally 2.0 folder not set: set PIKES_DR2 or paths.local.json",
}


class StepFailed(Exception):
    def __init__(self, script, returncode, tail):
        super().__init__("step failed (%s): %s\n%s" % (returncode, pathlib.Path(str(script)).name, tail))
        self.script = script
        self.returncode = returncode
        self.tail = tail


def _local(local_file):
    try:
        data = json.loads(pathlib.Path(local_file).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _pick(env, local, env_key, local_key):
    v = env.get(env_key) or local.get(local_key)
    return pathlib.Path(v) if v else None


def _root(env, local):
    return _pick(env, local, "PIKES_ROOT", "root") or SRC.parent


def resolve(env, local_file):
    """Returns {"DR1", "DR2", "ROOT"} as Paths; a missing game folder stops with a message naming the setting."""
    local = _local(local_file)
    out = {"DR1": _pick(env, local, "PIKES_DR1", "dr1"), "DR2": _pick(env, local, "PIKES_DR2", "dr2")}
    for k in ("DR1", "DR2"):
        if out[k] is None:
            raise SystemExit(_MISSING[k])
    out["ROOT"] = _root(env, local)
    return out


def __getattr__(name):
    if name == "ROOT":
        return _root(os.environ, _local(LOCAL_FILE))
    if name in ("DR1", "DR2"):
        return resolve(os.environ, LOCAL_FILE)[name]
    raise AttributeError(name)


def run_step(script, *args):
    """Runs one build script with the current Python, cwd = ROOT. Returns its stdout; raises StepFailed.

    The child starts through tools/run_script.py (or the tracer), which puts the script's folder first on sys.path
    as plain `python script.py` would: the friends' embeddable Python (python312._pth) runs in isolated path mode
    and would not."""
    cmd = [sys.executable, "-X", "utf8"]
    if not os.environ.get("PIKES_TRACE_DIR"):
        cmd.append(str(SRC / "tools" / "run_script.py"))
    else:                                        # the tracer puts the script's folder first itself

        tracer = SRC / "tools" / "trace_inputs.py"
        if not tracer.exists():
            raise SystemExit("PIKES_TRACE_DIR is set but source/tools/trace_inputs.py does not exist")
        trace_dir = pathlib.Path(os.environ["PIKES_TRACE_DIR"])
        trace_dir.mkdir(parents=True, exist_ok=True)
        cmd += [str(tracer), str(trace_dir / (pathlib.Path(str(script)).stem + ".json"))]
    cmd += [str(script)] + [str(a) for a in args]
    r = subprocess.run(cmd, cwd=str(__getattr__("ROOT")), capture_output=True, text=True,
                       encoding="utf-8", errors="replace")
    if r.returncode:
        raise StepFailed(script, r.returncode, (r.stdout[-3000:] + "\n" + r.stderr[-3000:]).strip())
    return r.stdout
