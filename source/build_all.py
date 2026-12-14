"""Builds everything Pikes Peak needs from the player's own game files, in one command (design spec 5.3).

  python build_all.py --dr1 DR1 --dr2 DR2 --root ROOT [--steps extract,base,stage,frontend,menus,check]
                      [--keep-work] [--check-menus]

  --dr1 / --dr2   the DiRT Rally and DiRT Rally 2.0 folders (read only; never written)
  --root          where everything is written (the install's _pikes_peak_poc, or a scratch or work\\next folder)
  --steps         the steps to run (default: all), always in this order:
    extract   every inputs.json entry from the games into ROOT (cache\\, work\\dr2files, work\\live_system,
              work\\grass_crowd, art_dr1\\, art_dr2\\), each checked against its stock SHA-256
    base      build_base.STEPS -> ROOT\\pikes\\base\\usa__pikes_peak.nefs (its cache step is skipped when extract
              ran in the same command)
    stage     rebuild_pikes' stages (grass + crowds + walls, trees + forest map, roadside objects + lighting)
              -> ROOT\\pikes\\usa__pikes_peak.nefs
    frontend  build_frontend_assets, build_catalogue, build_gravel, build_data_archive -> ROOT\\pikes_frontend.nefs; they read
              this run's stage archive
    menus     work\\live_system from the player's game_1.dat (extracted again here, so Repair can run this step
              alone), then build_menu.build -> ROOT\\menu
    check     reads the menus back, hashes the outputs -> ROOT\\build-result.json
  --keep-work     keep the intermediate archives (pikes\\base, grasscrowd, resets, trees), work\\base and cache\\.
                  Without it each one is deleted as soon as the next stage has read it (on success only; a failed
                  run leaves them for diagnosis).
  --check-menus   only compare the menu files of <DR2>\\game\\game_1.dat (size and FNV-1a 64, in memory) with
                  ROOT\\menu\\replace.txt: prints MENUS ok, or MENUS stale (replace.txt absent or different)

Stdout (UTF-8) carries only the protocol, one line each:
  PROGRESS <i> <n> <step> <text>   step i of n starts its part <text>
  RESULT ok <seconds>
  RESULT fail <code> <message>
  MENUS ok | MENUS stale           (--check-menus)
Exit codes: 0 ok; 1 any other failure; 2 a game file is missing, not stock or unreadable (InputMismatch), or the
player's game_1.dat menus are not what the menu builder needs (MenuSourceError); 3 disk full; 4 DiRT Rally 2.0 is
running; 5 usage error. Checks 5, 4 and 2 (every game file the chosen steps read exists: GAME_FILES) come before
anything is written. Step details go to ROOT\\logs\\build.log (appended), a failure's traceback also to stderr.

build-result.json: {"stage": SHA-256, "frontend": SHA-256, "menus": {file: SHA-256}, "files": {"stage": {path:
SHA-256}, "frontend": {path: SHA-256}} (extracted contents of each archive entry), "seconds": int, "peak_bytes":
int (most disk space used beyond what was in use at the start, sampled every 2 s), "versions": {python, numpy,
pillow, cryptography}}; hashes upper-case hex, null for an output that does not exist.

Children run with PYTHONHASHSEED=0 and PYTHONUTF8=1, PIKES_DR1 / PIKES_DR2 / PIKES_ROOT set to the arguments (and
paths.run_step's cwd = ROOT). Never writes game files.
"""
import argparse
import contextlib
import errno
import hashlib
import json
import os
import pathlib
import platform
import shutil
import sys
import threading
import time
import traceback

SRC = pathlib.Path(__file__).resolve().parent
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
import paths  # noqa: E402
import build_menu  # noqa: E402
import extract_inputs  # noqa: E402
import rebuild_pikes  # noqa: E402

STEP_NAMES = ("extract", "base", "stage", "frontend", "menus", "check")
ARCH = "usa__pikes_peak.nefs"
STAGE_OUT = pathlib.PurePosixPath("pikes") / ARCH
FRONTEND_OUT = pathlib.PurePosixPath("pikes_frontend.nefs")
GRAVEL_OUT = pathlib.PurePosixPath("pikes") / "usa__pikes_peak_gravel.nefs"   # build_gravel.py's road-look overlay
MENU_DIR = "menu"
MENU_FILES = ("screens.bin", "states.bin", "flow.bin", "replace.txt")
LIVE_SYSTEM = "work/live_system/"                  # inputs.json prefix of the live menu files
LOG = pathlib.PurePosixPath("logs") / "build.log"
RESULT = "build-result.json"
CHILD_ENV = {"PYTHONHASHSEED": "0", "PYTHONUTF8": "1"}
def numpy_cpu_pin():
    """NPY_DISABLE_CPU_FEATURES value: every SIMD feature numpy would dispatch to on this PC, so each child runs
    numpy's baseline code on every CPU (DEVELOPMENT.md section 3: same archive bytes on a friend's PC). numpy
    warns on names it does not dispatch, so the list comes from numpy itself, never hard-coded. '' if unavailable."""
    try:
        import numpy._core._multiarray_umath as m
        return " ".join(n for n in m.__cpu_dispatch__ if m.__cpu_features__.get(n))
    except (ImportError, AttributeError):
        return ""


SAMPLE_SECONDS = 2
STALE_TERRAIN = pathlib.PurePosixPath("work/grass/pikes_tracksplit.pssg")   # build_heightfield's copy of base's
# (part, script, reads the stage archive)
FRONTEND = (("assets", "build_frontend_assets.py", True), ("catalogue", "build_catalogue.py", False),
            ("gravel", "build_gravel.py", True), ("archive", "build_data_archive.py", True))

# ---------------------------------------------------------------- the game files the build reads directly
# Source: the traced builds of the friends-installer plan, Task 4 (task-4-report.md, "2. Audit of every direct game
# read", after fix round 2 dropped DirtFish) and Task 5 (base steps), every read under the two game folders, with
# the step whose scripts opened it. tests/test_build_all.py keeps it honest: the extract and menus files must equal
# what inputs.json reads, every location archive a chain script names must be listed, and with PIKES_TRACE_CHECK a
# traced build_all run must read exactly the base and stage files listed.
_PP = "tracks/locations/usa/pikes_peak/"
_DR1_ROUTES = ("route_0", "route_2", "route_4", "route_6")
_DR1_BASE = (["lod_overrides.xml"]                                        # convert.py (and widen.py inside it)
             + [r + "/" + f for r in _DR1_ROUTES for f in ("ai_track.xml", "grids.pssg", "replay_camera_config.xml",
                                                           "resetlines.cqtc", "track.jpk", "track.vis")]
             + [r + "/routesplit.pssg" for r in _DR1_ROUTES[:3]]          # route_6 has none
             + ["route_0/" + f for f in ("barrierlines.cqtc", "boundarylines.cqtc", "cameralines.cqtc", "niwater.xml",
                                         "terrain_lm_day.pssg")])
_DR1_BOTH = [r + "/" + f for r in _DR1_ROUTES for f in ("progress_track.xml", "trees.bin")]   # convert + trees
_DR1_STAGE = (["grass.grs", "objects.pssg", "objectstextures.pssg", "patchup_ot.pssg", "trees.pssg",
               "route_0/route_objecttypes.pssg"]                          # grass_grs, roadside, trees, forestmap
              + [r + "/" + f for r in _DR1_ROUTES for f in ("crowd_standing2.bin", "objects.ens",
                                                            "ornament_attributes.xml", "ornaments.bin",
                                                            "route_objects.pssg")])
_DR2_LOCATIONS = [   # archive stem, display name (language_eng.lng), steps; the stage step's donors are DLC-era
    ("usa__usa_rally_01", "New England, USA", ("extract", "base", "stage")),
    ("south_america__argentina_rally_01", "Argentina", ("extract", "stage")),
    ("australia__australia_rally_01", "Monaro, Australia", ("stage",)),
    ("poland__poland_rally_01", "Leczna County, Poland", ("stage",)),
    ("spain__spain_rally_01", "Ribadelles, Spain", ("stage",)),
    ("canada__trois_rivieres", "Trois-Rivieres, Canada (rallycross)", ("stage",)),
    ("norway__hell_rallycross", "Hell, Norway (rallycross)", ("stage",)),
    ("france__france_rally_01", "Monte Carlo, Monaco", ("stage",)),
    ("greece__greece_rally_02", "Argolis, Greece", ("stage",)),
    ("uk__scotland_rally_03", "Perth and Kinross, Scotland", ("stage",)),
]
# (game, path relative to that game's folder, name shown when it is missing, steps that read it)
GAME_FILES = (
    [("dr1", "drt.exe", "DiRT Rally", ("extract",)),                     # game.bin's header (pictures)
     ("dr1", "game.bin", "DiRT Rally", ("extract",)),
     ("dr1", _PP + "tracksplit.pssg", "DiRT Rally, Pikes Peak", ("extract",)),
     ("dr1", "tracks/locations/usa/pikes_peak_historic_02/tracksplit.pssg", "DiRT Rally, Pikes Peak", ("extract",))]
    + [("dr1", _PP + f, "DiRT Rally, Pikes Peak", ("base",)) for f in _DR1_BASE]
    + [("dr1", _PP + f, "DiRT Rally, Pikes Peak", ("base", "stage")) for f in _DR1_BOTH]
    + [("dr1", _PP + f, "DiRT Rally, Pikes Peak", ("stage",)) for f in _DR1_STAGE]
    + [("dr2", "dirtrally2.exe", "DiRT Rally 2.0", ("extract", "base", "stage", "menus")),   # archive headers, keys
       ("dr2", "game/game.dat", "DiRT Rally 2.0", ("extract",)),
       ("dr2", "game/game_1.dat", "DiRT Rally 2.0", ("extract", "menus"))]
    + [("dr2", "locations/%s.nefs" % stem, name, steps) for stem, name, steps in _DR2_LOCATIONS]
)
GAME_NAMES = {"dr1": "DiRT Rally", "dr2": "DiRT Rally 2.0"}
# A game folder missing more than this many of the files the steps read, and more than half of them, is reported as
# one item ("not a complete ... install (N of M files missing)"): it is the wrong folder, and 70 DR1 file names
# would say less. Fewer are each named (at most 13 for DR2, so a missing location archive is always named).
SUMMARY_OVER = 10


class UsageError(Exception):
    pass


class GameRunning(Exception):
    def __init__(self):
        super().__init__("DiRT Rally 2.0 is running: close it, then build again")


class MissingGameContent(Exception):
    """missing: items as shown, each a text or a (path, display name) pair. The message lists every one."""

    def __init__(self, missing):
        self.missing = [m if isinstance(m, str) else "%s (%s)" % m for m in missing]
        super().__init__("missing game content: " + "; ".join(self.missing))


class OutputError(Exception):
    """An output failed its read-back check."""


class _Parser(argparse.ArgumentParser):
    def error(self, message):                   # argparse would exit 2, which means "input mismatch" here
        raise UsageError("usage: %s" % message)


def parse_args(argv):
    p = _Parser(prog="build_all.py", description="Builds Pikes Peak from the game files.")
    p.add_argument("--dr1", required=True)
    p.add_argument("--dr2", required=True)
    p.add_argument("--root", required=True)
    p.add_argument("--steps", default=",".join(STEP_NAMES))
    p.add_argument("--keep-work", action="store_true")
    p.add_argument("--check-menus", action="store_true")
    a = p.parse_args(argv)
    steps = [s.strip() for s in a.steps.split(",") if s.strip()]
    bad = [s for s in steps if s not in STEP_NAMES]
    if bad or not steps or len(set(steps)) != len(steps):
        raise UsageError("usage: --steps takes a comma-separated list of %s (got %r)" % (",".join(STEP_NAMES), a.steps))
    a.steps = [s for s in STEP_NAMES if s in steps]
    a.dr1, a.dr2, a.root = (pathlib.Path(os.path.abspath(x)) for x in (a.dr1, a.dr2, a.root))
    return a


# ---------------------------------------------------------------- protocol and exit codes
def progress_line(i, n, step, text):
    return "PROGRESS %d %d %s %s" % (i, n, step, text)


_DISK_FULL_TEXT = ("[Errno 28]", "No space left on device", "[WinError 112]", "[WinError 39]",
                   "not enough space on the disk")
_WIN_DISK_FULL = (39, 112)                       # ERROR_HANDLE_DISK_FULL, ERROR_DISK_FULL


def _chain(exc):
    seen = []
    while exc is not None and exc not in seen:
        seen.append(exc)
        exc = exc.__cause__ or exc.__context__
    return seen


def _disk_full(exc):
    if isinstance(exc, OSError) and (exc.errno == errno.ENOSPC or getattr(exc, "winerror", None) in _WIN_DISK_FULL):
        return True
    return isinstance(exc, paths.StepFailed) and any(t in (exc.tail or "") for t in _DISK_FULL_TEXT)


def exit_code_for(exc):
    """The exit code for a failure: 3 disk full (anywhere in the cause chain, or in a child step's output), 5 usage,
    4 game running, 2 game content missing / not stock / unusable menus, else 1."""
    if any(_disk_full(e) for e in _chain(exc)):
        return 3
    if isinstance(exc, UsageError):
        return 5
    if isinstance(exc, GameRunning):
        return 4
    if isinstance(exc, (extract_inputs.InputMismatch, MissingGameContent, build_menu.MenuSourceError)):
        return 2
    if (isinstance(exc, paths.StepFailed) and exc.returncode == 2
            and pathlib.Path(str(exc.script)).name == "extract_inputs.py"):    # its CLI: 2 = input mismatch
        return 2
    return 1


def _one_line(s, limit=500):
    s = " ".join(str(s).split())
    return s if limit is None or len(s) <= limit else s[:limit - 3] + "..."


def message_for(exc):
    if isinstance(exc, paths.StepFailed):
        lines = [ln for ln in (exc.tail or "").splitlines() if ln.strip()]
        return _one_line("%s failed (exit %s): %s" % (pathlib.Path(str(exc.script)).name, exc.returncode,
                                                      lines[-1] if lines else "no output"))
    text = _one_line(exc, None if isinstance(exc, MissingGameContent) else 500)   # every missing file is named
    if isinstance(exc, (UsageError, GameRunning, MissingGameContent, extract_inputs.InputMismatch,
                        build_menu.MenuSourceError, OutputError)):
        return text
    if isinstance(exc, KeyboardInterrupt):
        return "interrupted"
    prefix = "disk full: " if exit_code_for(exc) == 3 else ""
    return prefix + (type(exc).__name__ + (": " + text if text else ""))


# ---------------------------------------------------------------- checks before anything is written
def game_running():
    return rebuild_pikes.game_running()          # one implementation (tasklist output compared as bytes)


def _check_games(dr1, dr2, steps):
    """Per game the steps read: (game, folder, folder exists, [(rel, name)] read, [(rel, name)] missing)."""
    roots = {"dr1": pathlib.Path(dr1), "dr2": pathlib.Path(dr2)}
    steps = set(steps)
    out = []
    for game in ("dr1", "dr2"):
        wanted = [(rel, name) for g, rel, name, used_by in GAME_FILES if g == game and steps & set(used_by)]
        if not wanted:
            continue
        ok = roots[game].is_dir()
        miss = [(rel, name) for rel, name in wanted if not ok or not (roots[game] / rel).is_file()]
        out.append((game, roots[game], ok, wanted, miss))
    return out


def missing_game_files(dr1, dr2, steps):
    """[(path shown, name)] of the GAME_FILES the given steps read that do not exist; a missing game folder is one
    entry (the folder) instead of all of its files."""
    out = []
    for game, root, ok, _wanted, miss in _check_games(dr1, dr2, steps):
        if not ok:
            out.append((str(root), GAME_NAMES[game] + " folder"))
        else:
            out += [(str(pathlib.PureWindowsPath(rel)), name) for rel, name in miss]
    return out


def missing_content(dr1, dr2, steps):
    """MissingGameContent naming everything the given steps need and do not find (a missing folder, a folder that
    is not that game: see SUMMARY_OVER, or each missing file), or None."""
    items = []
    for game, root, ok, wanted, miss in _check_games(dr1, dr2, steps):
        if not ok:
            items.append("%s (%s folder not found)" % (root, GAME_NAMES[game]))
        elif len(miss) > SUMMARY_OVER and 2 * len(miss) > len(wanted):
            items.append("%s is not a complete %s install (%d of %d files missing)"
                         % (root, GAME_NAMES[game], len(miss), len(wanted)))
        else:
            items += ["%s (%s)" % (pathlib.PureWindowsPath(rel), name) for rel, name in miss]
    return MissingGameContent(items) if items else None


# ---------------------------------------------------------------- outputs
def sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 24), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def nefs_diff():
    """source/tools/nefs_diff.py, imported late: nefs_read (which it imports) needs PIKES_DR2 set."""
    tools = str(SRC / "tools")
    if tools not in sys.path:
        sys.path.append(tools)
    import nefs_diff as module
    return module


def file_hashes(archive):
    """{entry path: SHA-256 of its extracted bytes}."""
    return {p: h.upper() for p, h in nefs_diff().file_hashes(archive).items()}


def read_replace(path):
    """{file name: (size, fnv64 hex)} from a replace.txt, or None when it does not exist."""
    path = pathlib.Path(path)
    if not path.is_file():
        return None
    rows = {}
    for ln in path.read_text(encoding="ascii", errors="replace").splitlines():
        parts = ln.split()
        if len(parts) == 3 and not ln.startswith(";"):
            rows[parts[2]] = (int(parts[0]), parts[1].lower())
    return rows


def menus_readback(root):
    """Each menu file parses and replace.txt names the live files this build read (size and FNV-1a 64)."""
    from ego_formats import read_xml
    root = pathlib.Path(root)
    rows = read_replace(root / MENU_DIR / "replace.txt") or {}
    for name in MENU_FILES[:3]:
        try:
            read_xml((root / MENU_DIR / name).read_bytes())
        except Exception as x:
            raise OutputError("menu %s does not read back (%s: %s)" % (name, type(x).__name__, x)) from x
        live = root / LIVE_SYSTEM / name
        if name not in rows:
            raise OutputError("menu replace.txt lacks %s" % name)
        if live.is_file():
            b = live.read_bytes()
            if rows[name] != (len(b), "%016x" % build_menu.fnv64(b)):
                raise OutputError("menu replace.txt does not match the live %s" % name)


def read_live_menus(dr2):
    """{name: bytes} of the live system/*.bin menu files of <DR2>\\game\\game_1.dat (inputs.json's live_system
    entries), read into memory."""
    dr2 = pathlib.Path(dr2)
    out = {}
    for e in extract_inputs.load():
        if e["out"].startswith(LIVE_SYSTEM):
            out[pathlib.PurePosixPath(e["out"]).stem] = extract_inputs.exe_nefs_read(
                dr2 / "dirtrally2.exe", dr2 / e["source"], e["entry"])
    return out


def versions():
    from importlib import metadata
    out = {"python": platform.python_version()}
    for key in ("numpy", "pillow", "cryptography"):
        try:
            out[key] = metadata.version(key)
        except metadata.PackageNotFoundError:
            out[key] = None
    return out


class DiskPeak:
    """Most disk space taken beyond the start (free bytes at the start minus the lowest free seen), sampled every
    SAMPLE_SECONDS on ROOT's drive and at every progress line."""

    def __init__(self, root, every=SAMPLE_SECONDS):
        self.root, self.every = root, every
        self.start_free = self.low = shutil.disk_usage(root).free
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def sample(self):
        try:
            free = shutil.disk_usage(self.root).free
        except OSError:
            return
        self.low = min(self.low, free)

    def _loop(self):
        while not self._stop.wait(self.every):
            self.sample()

    def start(self):
        self._thread.start()

    def stop(self):
        self._stop.set()
        self._thread.join()
        self.sample()

    @property
    def peak(self):
        return max(0, self.start_free - self.low)


# ---------------------------------------------------------------- the build
class Build:
    def __init__(self, args, proto):
        self.dr1, self.dr2, self.root = args.dr1, args.dr2, args.root
        self.keep = args.keep_work
        self.steps = args.steps
        self.proto = proto
        self.extracted = False
        self.t0 = time.time()
        self.i = 0
        self.disk = None

    def say(self, line):
        print(line, file=self.proto, flush=True)

    def progress(self, step, text):
        if self.disk:
            self.disk.sample()
        self.say(progress_line(self.i, len(self.steps), step, text))
        print("== %s %s (%d s)" % (step, text, time.time() - self.t0), flush=True)       # the log

    def remove(self, path):
        if not self.keep and path.exists():
            shutil.rmtree(path) if path.is_dir() else path.unlink()
            print("  removed %s" % path.relative_to(self.root).as_posix(), flush=True)

    def drop(self, name):
        """An intermediate stage archive has been read for the last time."""
        self.remove(self.root / "pikes" / name)

    def run(self):
        for self.i, step in enumerate(self.steps, 1):
            getattr(self, "step_" + step)()

    def step_extract(self):
        self.progress("extract", "inputs")
        extract_inputs.extract_all(self.dr1, self.dr2, self.root)
        self.extracted = True

    def step_base(self):
        import build_base
        import rebuild_pikes
        for name, script, args in build_base.STEPS:
            if name == "cache" and self.extracted:     # the extract step has just written cache\
                continue
            self.progress("base", name)
            rebuild_pikes.run(script, *args)
        if not self.keep:
            build_base.clean_work(self.root)
            self.remove(self.root / "cache")           # extract_inputs' copies; only the base step reads them

    def step_stage(self):
        import rebuild_pikes
        stale = self.root / STALE_TERRAIN              # build_heightfield reuses it when present: take this base's
        if stale.exists():
            stale.unlink()
        self.progress("stage", "resets")
        rebuild_pikes.stage_resets(self.root, self.drop)
        self.progress("stage", "trees")
        rebuild_pikes.stage_trees(self.root, self.drop)
        self.progress("stage", "objects")
        rebuild_pikes.stage_objects(self.root, self.root / STAGE_OUT, self.drop)

    def step_frontend(self):
        import rebuild_pikes
        stage = self.root / STAGE_OUT
        for part, script, reads_stage in FRONTEND:
            self.progress("frontend", part)
            rebuild_pikes.run(SRC / script, *([stage] if reads_stage else []))
        if not self.keep:
            self.remove(self.root / "work" / "gravel_src")   # extract_inputs' DR1 gravel tracksplit (build_gravel)

    def step_menus(self):
        self.progress("menus", "build")
        extract_inputs.extract_all(self.dr1, self.dr2, self.root, only={LIVE_SYSTEM})
        build_menu.build(self.root / LIVE_SYSTEM, self.root / MENU_DIR)

    def step_check(self):
        self.progress("check", "hashes")
        if (self.root / MENU_DIR / "replace.txt").is_file():
            menus_readback(self.root)
        result = {"stage": None, "frontend": None, "gravel": None, "menus": {},
                  "files": {"stage": None, "frontend": None, "gravel": None}}
        for key, rel in (("stage", STAGE_OUT), ("frontend", FRONTEND_OUT), ("gravel", GRAVEL_OUT)):
            p = self.root / rel
            if p.is_file():
                result[key] = sha256_file(p)
                result["files"][key] = file_hashes(p)
        for name in MENU_FILES:
            p = self.root / MENU_DIR / name
            result["menus"][name] = sha256_file(p) if p.is_file() else None
        self.disk.sample()
        result.update(seconds=int(time.time() - self.t0), peak_bytes=int(self.disk.peak), versions=versions())
        tmp = self.root / (RESULT + ".part")
        tmp.write_text(json.dumps(result, indent=1) + "\n", encoding="utf-8")
        os.replace(tmp, self.root / RESULT)
        print("  stage %s, frontend %s, gravel %s" % (result["stage"], result["frontend"], result["gravel"]), flush=True)


def _fail(proto, exc):
    code = exit_code_for(exc)
    print("RESULT fail %d %s" % (code, message_for(exc)), file=proto, flush=True)
    return code


def check_menus(args, proto):
    """--check-menus: MENUS ok when ROOT\\menu\\replace.txt names exactly the player's live menu files."""
    try:
        missing = missing_content(args.dr1, args.dr2, ["menus"])
        if missing:
            raise missing
        try:
            live = read_live_menus(args.dr2)
        except MemoryError:
            raise
        except Exception as x:                   # a missing entry, a damaged header or block: as extract_all says
            raise extract_inputs.InputMismatch(LIVE_SYSTEM, args.dr2 / "game" / "game_1.dat", None, None, None,
                                               "unreadable (%s: %s)" % (type(x).__name__, x)) from x
        rows = read_replace(args.root / MENU_DIR / "replace.txt")
        ok = rows is not None and all(rows.get(n + ".bin") == (len(b), "%016x" % build_menu.fnv64(b))
                                      for n, b in live.items())
    except BaseException as e:                   # SystemExit / KeyboardInterrupt too: the app reads one line
        return _fail(proto, e)
    print("MENUS ok" if ok else "MENUS stale", file=proto, flush=True)
    return 0


def main(argv=None, out=None):
    proto = out if out is not None else sys.stdout
    try:
        args = parse_args(sys.argv[1:] if argv is None else argv)
    except UsageError as e:
        return _fail(proto, e)
    # the game folders and ROOT are the arguments, for this process too (readers such as vendor/extract_nefs.py
    # resolve paths.DR2 when imported; a friend's PC has no paths.local.json), and for every child
    pin, pin_note = numpy_cpu_pin(), None
    if os.environ.get("NPY_DISABLE_CPU_FEATURES") not in (None, "", pin):      # an explicit setting wins
        pin_note = "NPY_DISABLE_CPU_FEATURES kept as set by the caller: %s (computed pin: %s)" % (
            os.environ["NPY_DISABLE_CPU_FEATURES"], pin)
    elif pin:
        os.environ["NPY_DISABLE_CPU_FEATURES"] = pin
    os.environ.update(CHILD_ENV, PIKES_DR1=str(args.dr1), PIKES_DR2=str(args.dr2), PIKES_ROOT=str(args.root))
    if args.check_menus:
        return check_menus(args, proto)
    try:
        if game_running():
            raise GameRunning()
        missing = missing_content(args.dr1, args.dr2, args.steps)
        if missing:
            raise missing
    except BaseException as e:                   # anything at all: one RESULT line, ROOT not created
        return _fail(proto, e)

    b = Build(args, proto)
    log = None
    try:
        args.root.mkdir(parents=True, exist_ok=True)
        b.disk = DiskPeak(args.root)
        b.disk.start()
        (args.root / LOG).parent.mkdir(parents=True, exist_ok=True)
        log = open(args.root / LOG, "a", encoding="utf-8", errors="replace")
        with contextlib.redirect_stdout(log):
            print("==== build_all %s: steps %s%s, Python %s" % (time.strftime("%Y-%m-%d %H:%M:%S"),
                                                                 ",".join(args.steps),
                                                                 " (keep work)" if args.keep_work else "",
                                                                 platform.python_version()), flush=True)
            if pin_note:
                print(pin_note, flush=True)
            b.run()
            print("==== ok (%d s)" % (time.time() - b.t0), flush=True)
    except BaseException as e:                       # every failure ends in one RESULT line and an exit code
        text = "".join(traceback.format_exception(e))   # a StepFailed's message carries the child's output tail
        if log:
            log.write("==== failed\n" + text + "\n")
            log.flush()
        sys.stderr.write(text + "\n")
        return _fail(proto, e)
    finally:
        if b.disk:
            b.disk.stop()
        if log:
            log.close()
    print("RESULT ok %d" % (time.time() - b.t0), file=proto, flush=True)
    return 0


if __name__ == "__main__":
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
