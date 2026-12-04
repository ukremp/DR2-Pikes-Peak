"""Privacy lint: blocks game content and personal details from the repository.

Usage: python release/lint.py [--staged | PATH ...]
Exit code 0 means clean.
"""
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
PRIVATE_FILE = ROOT / ".lint-private.txt"
ALLOW_FILE = ROOT / "release" / "lint-allow.txt"
MAX_BYTES = 5 * 1024 * 1024
GAME_EXTS = {".nefs", ".pssg", ".tpk", ".ctpk", ".heightfield", ".grs", ".dat"}
MAGICS = (b"PSSG", b"NeFS")
MAGIC_WINDOW = 256

# A drive letter standing alone, followed by a slash. System32 and friends are fine.
DRIVE_RE = re.compile(r"(?<![A-Za-z0-9_])([A-Za-z]):[\\/]")
SYSTEM_RE = re.compile(r"(?i)^[A-Za-z]:[\\/]windows[\\/]")
USER_RE = re.compile(r"(?i)(?:[A-Za-z]:[\\/]|/[a-z]/|/mnt/[a-z]/)users[\\/]")
KEY_RE = re.compile(r"""fromhex\(\s*[rbf]*["'][0-9a-fA-F\s]{32,}["']\s*\)""")
# Binaries (exe, dll): the printable runs that `strings` would find, in ASCII and in UTF-16LE (both byte alignments).
MIN_RUN = 5
ASCII_RUN = re.compile(rb"[\x20-\x7e]{%d,}" % MIN_RUN)
UTF16_RUN = re.compile(rb"(?:[\x20-\x7e]\x00){%d,}" % MIN_RUN)


def load_private(path=None):
    path = PRIVATE_FILE if path is None else pathlib.Path(path)
    if not path.exists():
        return []
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    return [s.strip() for s in lines if s.strip() and not s.startswith("#")]


def load_allow():
    """Exact strings (fictional test fixtures) that the drive-path rule skips."""
    if not ALLOW_FILE.exists():
        return []
    lines = ALLOW_FILE.read_text(encoding="utf-8", errors="replace").splitlines()
    return [s.strip() for s in lines if s.strip() and not s.startswith("#")]


PATH_END = "\"'`;,) \t\r\n"


def _allowed_at(text, pos, allow):
    """True when the whole path token at pos equals an allowlist entry."""
    for a in allow:
        if text.startswith(a, pos):
            end = pos + len(a)
            if end >= len(text) or text[end] in PATH_END:
                return True
    return False


def scan_text(name, text, private, allow=()):
    problems = []
    low = text.lower()
    for s in private:
        if s.lower() in low:
            problems.append("%s: contains a private string" % name)
            break
    for m in DRIVE_RE.finditer(text):
        if SYSTEM_RE.match(text[m.start():m.start() + 12]):
            continue
        if _allowed_at(text, m.start(), allow):
            continue
        problems.append("%s: drive path (%s:)" % (name, m.group(1)))
        break
    if USER_RE.search(text):
        problems.append("%s: user folder path" % name)
    if name.endswith(".py") and KEY_RE.search(text):
        problems.append("%s: literal key in fromhex()" % name)
    return problems


def binary_strings(data):
    """The printable ASCII and UTF-16LE runs of a binary, one per line."""
    runs = [m.group().decode("ascii") for m in ASCII_RUN.finditer(data)]
    # the search tries every offset, so runs at odd offsets are found too
    runs += [m.group().decode("utf-16-le") for m in UTF16_RUN.finditer(data)]
    return "\n".join(runs)


def scan_file(path, private, allow=()):
    path = pathlib.Path(path)
    try:
        name = path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        name = path.name
    size = path.stat().st_size
    if size > MAX_BYTES:
        problems = ["%s: game file extension" % name] if path.suffix.lower() in GAME_EXTS else []
        return problems + ["%s: larger than 5 MB (%d bytes)" % (name, size)]
    return scan_bytes(name, path.read_bytes(), private, allow)


def scan_bytes(name, data, private, allow=()):
    """The checks of scan_file on a file's content; name is its path (the extension counts)."""
    problems = []
    if pathlib.PurePosixPath(name).suffix.lower() in GAME_EXTS:
        problems.append("%s: game file extension" % name)
    if len(data) > MAX_BYTES:
        problems.append("%s: larger than 5 MB (%d bytes)" % (name, len(data)))
        return problems
    head = data[:MAGIC_WINDOW]
    for magic in MAGICS:
        if magic in head:
            problems.append("%s: game archive magic %s" % (name, magic.decode()))
    if b"\0" not in data[:4096]:
        problems += scan_text(name, data.decode("utf-8", errors="replace"), private, allow)
    else:
        problems += scan_text(name, binary_strings(data), private, allow)
    return problems


def _git(args):
    out = subprocess.run(["git", "-c", "core.quotepath=off", args[0], "-z"] + args[1:],
                         cwd=str(ROOT), capture_output=True, check=True).stdout
    names = out.decode("utf-8", errors="replace").split(chr(0))
    return [ROOT / n for n in names if n]


def collect(argv):
    """Return (files, errors). errors are usage or missing-path messages."""
    if argv == ["--staged"]:
        return _git(["diff", "--cached", "--name-only", "--diff-filter=ACMR"]), []
    files, errors = [], []
    for arg in argv:
        if arg.startswith("-"):
            errors.append("unknown option or misplaced argument: %s" % arg)
            continue
        p = pathlib.Path(arg)
        if p.is_dir():
            rel = p.resolve().relative_to(ROOT).as_posix() or "."
            files += [f for f in _git(["ls-files", "-co", "--exclude-standard", "--", rel])
                      if f.is_file()]
        elif p.is_file():
            files.append(p)
        else:
            errors.append("path not found: %s" % arg)
    return files, errors


def main(argv):
    if not argv:
        print("usage: lint.py [--staged | PATH ...]")
        return 2
    private = load_private()
    allow = load_allow()
    files, errors = collect(argv)
    if errors:
        for e in errors:
            print("LINT: " + e)
        return 2
    problems = []
    for f in files:
        if f.is_file():
            problems += scan_file(f, private, allow)
        else:
            problems.append("%s: staged file is not readable" % f.name)
    for p in problems:
        print("LINT: " + p)
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
