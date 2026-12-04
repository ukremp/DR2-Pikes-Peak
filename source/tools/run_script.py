"""Runs a build script exactly as `python SCRIPT ARGS` would, also in Python's isolated path mode.

Usage: run_script.py SCRIPT [ARGS...]

The friends' runtime is python.org's embeddable Python, whose python312._pth puts it in isolated path mode: the
script's own folder is never put first on sys.path (as with -P or PYTHONSAFEPATH=1) and PYTHONPATH is ignored, so
a step script that imports a module next to it (paths, nefs_read, ...) fails. paths.run_step therefore starts every
child through this launcher. It drops its own folder from sys.path, puts the script's folder first, sets
sys.argv = [SCRIPT, *ARGS] and runs the script as __main__; exit codes, SystemExit and tracebacks are those of the
script. Standard library only (it is imported before the script's folder is on sys.path).
"""
import os
import runpy
import sys


def main(argv):
    if not argv:
        sys.stderr.write("usage: run_script.py SCRIPT [ARGS...]\n")
        return 2
    script = os.path.abspath(argv[0])
    here = os.path.normcase(os.path.dirname(os.path.abspath(__file__)))
    sys.path[:] = [p for p in sys.path if os.path.normcase(os.path.abspath(p or ".")) != here]
    sys.path.insert(0, os.path.dirname(script))
    sys.argv = [script] + list(argv[1:])
    runpy.run_path(script, run_name="__main__")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
