"""source/build_all.py: one command from the player's game files to every Pikes Peak output (spec 5.3).

Everything here is fast and needs no game files: the build's own steps are stubbed. The golden run (a real build
from stock game files, about 10 minutes) is not a unit test; DEVELOPMENT.md section 3 records it.

GameFilesTest.test_matches_trace also checks GAME_FILES against the reads of a traced build: run build_all.py with
PIKES_TRACE_DIR=<folder>, then the tests with PIKES_TRACE_CHECK=<that folder>. It is skipped otherwise.
"""
import contextlib
import errno
import io
import json
import os
import pathlib
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
POC = HERE.parent
SRC_DIR = POC / "source"
for p in (SRC_DIR, SRC_DIR / "tools"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
import build_all  # noqa: E402
import build_menu  # noqa: E402
import extract_inputs  # noqa: E402
import paths  # noqa: E402

ARCH = "usa__pikes_peak.nefs"
TRACE_CHECK = os.environ.get("PIKES_TRACE_CHECK")
CHILD_KEYS = ("PYTHONHASHSEED", "PYTHONUTF8", "NPY_DISABLE_CPU_FEATURES", "PIKES_ROOT", "PIKES_DR1", "PIKES_DR2")


def dr2_configured():
    try:
        return paths.DR2.is_dir()
    except SystemExit:
        return False


def real_games():
    """(DR1, DR2) when both games are configured on this PC (paths.local.json or PIKES_*), else (None, None)."""
    try:
        dr1, dr2 = paths.DR1, paths.DR2
    except SystemExit:
        return None, None
    if (dr1 / "drt.exe").is_file() and (dr2 / "dirtrally2.exe").is_file():
        return dr1, dr2
    return None, None


REAL_DR1, REAL_DR2 = real_games()
NO_GAME_CONFIG = ("PIKES_DR1", "PIKES_DR2", "PIKES_ROOT")
FRESH_IMPORTS = ("extract_nefs", "nefs_read", "nefslib")      # their import resolves paths.DR2


@contextlib.contextmanager
def no_local_config():
    """As on a friend's PC: no PIKES_* variables, no paths.local.json, and the modules that read paths.DR2 at import
    not imported yet. Only those modules are swapped (not all of sys.modules: re-importing cryptography's native
    bindings breaks it); afterwards the earlier copies come back and the ones imported here are dropped."""
    saved = {m: sys.modules.pop(m) for m in FRESH_IMPORTS if m in sys.modules}
    try:
        with tempfile.TemporaryDirectory() as t, mock.patch.dict(os.environ), \
                mock.patch.object(paths, "LOCAL_FILE", pathlib.Path(t) / "none.json"):
            for k in NO_GAME_CONFIG:
                os.environ.pop(k, None)
            yield
    finally:
        for m in FRESH_IMPORTS:
            sys.modules.pop(m, None)
        sys.modules.update(saved)


def fake_tasklist(stdout):
    """subprocess.run stand-in returning `stdout` bytes, decoded the way subprocess would (text / encoding /
    errors), so a strict decode of an OEM code page line fails as it does on a localized Windows."""
    def run(cmd, **kw):
        out = stdout
        if kw.get("text") or kw.get("encoding") or kw.get("errors") or kw.get("universal_newlines"):
            out = stdout.decode(kw.get("encoding") or "utf-8", kw.get("errors") or "strict")
        return subprocess.CompletedProcess(cmd, 0, out, b"" if isinstance(out, bytes) else "")
    return run


def touch(p, data=b"x"):
    p = pathlib.Path(p)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


def fake_games(tmp):
    """A DR1 and a DR2 folder holding every GAME_FILES entry (empty files)."""
    roots = {"dr1": pathlib.Path(tmp) / "dr1", "dr2": pathlib.Path(tmp) / "dr2"}
    for game, rel, _name, _steps in build_all.GAME_FILES:
        touch(roots[game] / rel, b"")
    return roots["dr1"], roots["dr2"]


class Run:
    """main() with its stdout captured and the environment restored afterwards."""

    def __init__(self, test):
        self.test = test

    def __call__(self, argv):
        out = io.StringIO()
        with mock.patch.dict(os.environ), contextlib.redirect_stderr(io.StringIO()):
            code = build_all.main(list(argv), out=out)
        return code, out.getvalue().splitlines()


class ProgressTest(unittest.TestCase):
    def test_format(self):
        self.assertEqual(build_all.progress_line(3, 6, "stage", "trees"), "PROGRESS 3 6 stage trees")


class ErrorTest(unittest.TestCase):
    def mismatch(self):
        return extract_inputs.InputMismatch("cache/x.pssg", pathlib.Path("locations/a.nefs"), "AA", "BB")

    def test_enospc_is_disk_full(self):
        self.assertEqual(build_all.exit_code_for(OSError(errno.ENOSPC, "x")), 3)
        self.assertEqual(build_all.exit_code_for(self.mismatch()), 2)

    def test_disk_full_in_a_child_step(self):
        for tail in ("OSError: [Errno 28] No space left on device",
                     "OSError: [WinError 112] There is not enough space on the disk"):
            with self.subTest(tail=tail):
                self.assertEqual(build_all.exit_code_for(paths.StepFailed("pack.py", 1, "Traceback\n" + tail)), 3)

    def test_disk_full_as_a_cause(self):
        try:
            try:
                raise OSError(errno.ENOSPC, "No space left on device")
            except OSError as x:
                raise RuntimeError("write failed") from x
        except RuntimeError as e:
            self.assertEqual(build_all.exit_code_for(e), 3)

    def test_codes(self):
        cases = [
            (paths.StepFailed("extract_inputs.py", 2, "input mismatch: ..."), 2),   # build_base's cache step
            (paths.StepFailed("convert.py", 2, "usage"), 1),
            (paths.StepFailed("convert.py", 1, "boom"), 1),
            (build_menu.MenuSourceError("tt_stage_select"), 2),
            (build_all.MissingGameContent([("game\\game_1.dat", "DiRT Rally 2.0")]), 2),
            (build_all.GameRunning(), 4),
            (build_all.UsageError("x"), 5),
            (RuntimeError("x"), 1),
            (KeyboardInterrupt(), 1),
        ]
        for exc, code in cases:
            with self.subTest(exc=repr(exc)):
                self.assertEqual(build_all.exit_code_for(exc), code)

    def test_message_is_one_line(self):
        e = paths.StepFailed("build_trees.py", 1, "Traceback (most recent call last):\n  File x\nValueError: bad")
        msg = build_all.message_for(e)
        self.assertNotIn("\n", msg)
        self.assertIn("build_trees.py", msg)
        self.assertIn("ValueError: bad", msg)
        self.assertNotIn("\n", build_all.message_for(AssertionError("a\nb")))

    def test_game_running(self):
        with tempfile.TemporaryDirectory() as t:
            dr1, dr2 = fake_games(t)
            root = pathlib.Path(t) / "root"
            with mock.patch.object(build_all, "game_running", return_value=True), \
                    mock.patch.object(extract_inputs, "extract_all") as ex, \
                    mock.patch.object(paths, "run_step") as run:
                code, lines = Run(self)(["--dr1", str(dr1), "--dr2", str(dr2), "--root", str(root)])
            self.assertEqual(code, 4)
            self.assertEqual(len(lines), 1)
            self.assertTrue(lines[0].startswith("RESULT fail 4 "), lines)
            self.assertFalse(root.exists(), "wrote before the game check")
            ex.assert_not_called()
            run.assert_not_called()


class PrecheckTest(unittest.TestCase):
    """Whatever goes wrong before the build starts ends in one RESULT line, with ROOT unwritten."""

    # tasklist piped on a German Windows: OEM code page 850, u-umlaut = 0x81 (invalid in cp1252 and in UTF-8)
    NO_TASKS_DE = b"INFORMATION: Es werden keine Aufgaben mit den angegebenen Kriterien ausgef\x81hrt.\r\n"
    RUNNING = b"dirtrally2.exe               12345 Console                    1  2.104.320 K\r\n"

    def test_tasklist_in_an_oem_code_page(self):
        import rebuild_pikes
        for fn in (build_all.game_running, rebuild_pikes.game_running):
            with self.subTest(fn=fn.__module__):
                with mock.patch("subprocess.run", side_effect=fake_tasklist(self.NO_TASKS_DE)):
                    self.assertFalse(fn())
                with mock.patch("subprocess.run", side_effect=fake_tasklist(self.NO_TASKS_DE + self.RUNNING)):
                    self.assertTrue(fn())

    def unexpected(self, **patches):
        with tempfile.TemporaryDirectory() as t:
            dr1, dr2 = fake_games(t)
            root = pathlib.Path(t) / "root"
            with contextlib.ExitStack() as stack:
                for name, effect in patches.items():
                    stack.enter_context(mock.patch.object(build_all, name, side_effect=effect))
                code, lines = Run(self)(["--dr1", str(dr1), "--dr2", str(dr2), "--root", str(root)])
            self.assertFalse(root.exists(), "wrote before the checks passed")
        return code, lines

    def test_unexpected_error_in_the_file_check(self):
        code, lines = self.unexpected(game_running=lambda: False,
                                      missing_content=PermissionError(13, "Access is denied", "x.nefs"))
        self.assertEqual(code, 1)
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("RESULT fail 1 PermissionError"), lines)

    def test_unexpected_error_in_the_game_check(self):
        code, lines = self.unexpected(game_running=UnicodeDecodeError("utf-8", b"\x81", 0, 1, "invalid start byte"))
        self.assertEqual(code, 1)
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("RESULT fail 1 UnicodeDecodeError"), lines)


class UsageTest(unittest.TestCase):
    def check(self, argv):
        code, lines = Run(self)(argv)
        self.assertEqual(code, 5)
        self.assertEqual(len(lines), 1, lines)
        self.assertTrue(lines[0].startswith("RESULT fail 5 "), lines)

    def test_missing_argument(self):
        self.check(["--dr1", "a", "--dr2", "b"])

    def test_unknown_option(self):
        self.check(["--dr1", "a", "--dr2", "b", "--root", "c", "--bogus"])

    def test_unknown_step(self):
        self.check(["--dr1", "a", "--dr2", "b", "--root", "c", "--steps", "extract,paint"])


class GameFilesTest(unittest.TestCase):
    def test_missing_archive_is_named(self):
        with tempfile.TemporaryDirectory() as t:
            dr1, dr2 = fake_games(t)
            (dr2 / "locations" / "greece__greece_rally_02.nefs").unlink()
            root = pathlib.Path(t) / "root"
            with mock.patch.object(build_all, "game_running", return_value=False), \
                    mock.patch.object(extract_inputs, "extract_all") as ex:
                code, lines = Run(self)(["--dr1", str(dr1), "--dr2", str(dr2), "--root", str(root)])
            self.assertEqual(code, 2)
            self.assertEqual(lines, ["RESULT fail 2 missing game content: locations\\greece__greece_rally_02.nefs "
                                     "(Argolis, Greece)"])
            self.assertFalse(root.exists(), "wrote before the game file check")
            ex.assert_not_called()

    def test_every_missing_file_is_listed(self):
        with tempfile.TemporaryDirectory() as t:
            dr1, dr2 = fake_games(t)
            (dr2 / "locations" / "uk__scotland_rally_03.nefs").unlink()
            (dr1 / "tracks/locations/usa/pikes_peak/route_4/track.jpk").unlink()
            got = build_all.missing_game_files(dr1, dr2, build_all.STEP_NAMES)
            self.assertEqual(got, [("tracks\\locations\\usa\\pikes_peak\\route_4\\track.jpk", "DiRT Rally, Pikes Peak"),
                                   ("locations\\uk__scotland_rally_03.nefs", "Perth and Kinross, Scotland")])

    def test_only_the_selected_steps_files(self):
        with tempfile.TemporaryDirectory() as t:
            dr1, dr2 = fake_games(t)
            for rel in ("locations/uk__scotland_rally_03.nefs", "game/game.dat"):
                (dr2 / rel).unlink()
            self.assertEqual(build_all.missing_game_files(dr1, dr2, ["menus"]), [])
            self.assertEqual(build_all.missing_game_files(dr1, dr2, ["frontend", "check"]), [])
            (dr2 / "game" / "game_1.dat").unlink()
            self.assertEqual(build_all.missing_game_files(dr1, dr2, ["menus"]), [("game\\game_1.dat", "DiRT Rally 2.0")])

    def result_line(self, dr1, dr2):
        root = pathlib.Path(dr2).parent / "root"
        with mock.patch.object(build_all, "game_running", return_value=False):
            code, lines = Run(self)(["--dr1", str(dr1), "--dr2", str(dr2), "--root", str(root)])
        self.assertFalse(root.exists())
        self.assertEqual((code, len(lines)), (2, 1), lines)
        return lines[0]

    def test_incomplete_install_is_summarised(self):
        """A folder that holds hardly any of a game's files (a wrong folder) is one item with the counts."""
        with tempfile.TemporaryDirectory() as t:
            dr1, dr2 = fake_games(t)
            wrong = pathlib.Path(t) / "some other game"
            wrong.mkdir()
            (wrong / "drt.exe").write_bytes(b"")
            n = sum(1 for g, *_ in build_all.GAME_FILES if g == "dr1")
            self.assertEqual(self.result_line(wrong, dr2),
                             "RESULT fail 2 missing game content: %s is not a complete DiRT Rally install "
                             "(%d of %d files missing)" % (wrong, n - 1, n))

    def test_every_missing_file_is_named_in_full(self):
        """Fewer missing than that: every one is named, however long the line gets (no cut)."""
        with tempfile.TemporaryDirectory() as t:
            dr1, dr2 = fake_games(t)
            gone = [r for g, r, _n, s in build_all.GAME_FILES if g == "dr1" and "stage" in s][:12]
            gone_dr2 = [r for g, r, _n, s in build_all.GAME_FILES if g == "dr2" and tuple(s) == ("stage",)]
            self.assertEqual(len(gone_dr2), 8)                        # the stage-only (DLC-era) donor archives
            for r in gone:
                (dr1 / r).unlink()
            for r in gone_dr2:
                (dr2 / r).unlink()
            line = self.result_line(dr1, dr2)
            self.assertGreater(len(line), 500)
            self.assertNotIn("...", line)
            self.assertNotIn("not a complete", line)
            for r in gone + gone_dr2:
                self.assertIn(str(pathlib.PureWindowsPath(r)) + " (", line)
            self.assertIn("(Monte Carlo, Monaco)", line)

    def test_missing_game_folder_message(self):
        with tempfile.TemporaryDirectory() as t:
            dr1, dr2 = fake_games(t)
            gone = pathlib.Path(t) / "nowhere"
            self.assertEqual(self.result_line(gone, dr2),
                             "RESULT fail 2 missing game content: %s (DiRT Rally folder not found)" % gone)

    def test_missing_game_folder_is_one_line(self):
        with tempfile.TemporaryDirectory() as t:
            dr1, dr2 = fake_games(t)
            gone = pathlib.Path(t) / "nowhere"
            got = build_all.missing_game_files(gone, dr2, build_all.STEP_NAMES)
            self.assertEqual(got, [(str(gone), "DiRT Rally folder")])

    def test_well_formed(self):
        seen = set()
        for game, rel, name, steps in build_all.GAME_FILES:
            with self.subTest(rel=rel):
                self.assertIn(game, ("dr1", "dr2"))
                self.assertEqual(rel, pathlib.PurePosixPath(rel).as_posix())
                self.assertFalse(rel.startswith("/") or ":" in rel or "\\" in rel)
                self.assertTrue(name and name.isascii())
                self.assertTrue(steps and set(steps) <= set(build_all.STEP_NAMES), steps)
                self.assertNotIn((game, rel.lower()), seen)
                seen.add((game, rel.lower()))

    def test_extract_and_menus_entries_match_inputs_json(self):
        """GAME_FILES' extract and menus files are exactly the game files inputs.json reads (plus the exe whose
        headers the exe-headed archives and DR1's game.bin need)."""
        entries = extract_inputs.load()

        def needs(es):
            want = {(e["game"], e["source"]) for e in es}
            if any(e["method"] in ("exe_nefs", "texture_png") and not e["source"].endswith("game.nefs") for e in es):
                want.add(("dr2", "dirtrally2.exe"))
            if any(e["method"] == "tpk_png" for e in es):
                want.add(("dr1", "drt.exe"))
            return want

        def tagged(step):
            return {(g, r) for g, r, _n, steps in build_all.GAME_FILES if step in steps}

        self.assertEqual(tagged("extract"), needs(entries))
        self.assertEqual(tagged("menus"), needs([e for e in entries if e["out"].startswith(build_all.LIVE_SYSTEM)]))

    def test_location_archives_named_by_the_chain_are_listed(self):
        """Every location archive a build script names (a "region__location" string) is a GAME_FILES entry."""
        import build_base
        import rebuild_pikes
        scripts = {s.name for _n, s, _a in build_base.STEPS}
        scripts |= set(re.findall(r'HERE / "(\w+\.py)"', (SRC_DIR / "rebuild_pikes.py").read_text(encoding="utf-8")))
        scripts |= {s for _t, s, _a in build_all.FRONTEND} | {"extract_inputs.py", "build_menu.py", "rebuild_pikes.py"}
        todo, done = list(scripts), set()
        while todo:                                   # and the source modules they import
            name = todo.pop()
            if name in done or not (SRC_DIR / name).is_file():
                continue
            done.add(name)
            text = (SRC_DIR / name).read_text(encoding="utf-8")
            todo += [m + ".py" for m in re.findall(r"^\s*(?:from|import)\s+(\w+)", text, re.M)]
            todo += [m + ".py" for line in re.findall(r"^\s*import\s+([\w, ]+)", text, re.M) for m in
                     re.split(r"\s*,\s*", line.strip())]
        self.assertTrue({"build_roadside.py", "build_trees.py", "convert.py", "build_lighting.py"} <= done, done)
        listed = {r for g, r, _n, _s in build_all.GAME_FILES if g == "dr2"}
        named = set()
        for name in done:
            text = (SRC_DIR / name).read_text(encoding="utf-8")
            named |= set(re.findall(r"""["']([a-z]+(?:_[a-z]+)*__[a-z0-9]+(?:_[a-z0-9]+)*)(?:\.nefs)?["']""", text))
        named -= {"usa__pikes_peak", "usa__pikes_peak_gravel"}       # the build's own archives
        self.assertTrue(named, "no archive names found")
        for loc in sorted(named):
            with self.subTest(archive=loc):
                self.assertIn("locations/%s.nefs" % loc, listed)

    @unittest.skipUnless(TRACE_CHECK, "PIKES_TRACE_CHECK not set")
    def test_matches_trace(self):
        """Against a traced build_all run: every game file a child step opened is listed for that step, and every
        base / stage entry was opened by that step (extract and menus run in-process; inputs.json covers them)."""
        step_of = {}
        import build_base
        for _n, s, _a in build_base.STEPS:
            step_of[s.stem] = "extract" if s.stem == "extract_inputs" else "base"
        for s in re.findall(r'HERE / "(\w+)\.py"', (SRC_DIR / "rebuild_pikes.py").read_text(encoding="utf-8")):
            step_of[s] = "stage"
        for _t, s, _a in build_all.FRONTEND:
            step_of[pathlib.Path(s).stem] = "frontend"
        roots = {"dr1": str(paths.DR1).lower().replace("/", "\\"), "dr2": str(paths.DR2).lower().replace("/", "\\")}
        poc = str(POC).lower()
        got = set()
        files = sorted(pathlib.Path(TRACE_CHECK).glob("*.json"))
        self.assertTrue(files, TRACE_CHECK)
        for f in files:
            self.assertIn(f.stem, step_of, "trace of an unknown step script")
            for r in json.loads(f.read_text(encoding="utf-8"))["reads"]:
                p = r["path"].lower().replace("/", "\\")
                for game in ("dr2", "dr1"):          # DR2 first: <POC> sits inside it and is not a game file
                    if p.startswith(roots[game] + "\\") and not p.startswith(poc):
                        got.add((step_of[f.stem], game, p[len(roots[game]) + 1:].replace("\\", "/")))
                        break
        listed = {(s, g, r.lower()) for g, r, _n, steps in build_all.GAME_FILES for s in steps}
        self.assertEqual(sorted(got - listed), [], "game files read but not in GAME_FILES")
        traced_steps = {s for s, _g, _r in got}
        stale = sorted(x for x in listed - got if x[0] in ("base", "stage") and x[0] in traced_steps)
        self.assertEqual(stale, [], "GAME_FILES entries no traced step read")


class FakeChain:
    """Stands in for paths.run_step: records each call and its child environment, writes what the next step
    expects (stage archives, the frontend archive, base's work files)."""

    def __init__(self, root, fail=None):
        self.root, self.fail = pathlib.Path(root), fail
        self.calls, self.env = [], []

    def names(self):
        return [c[0] for c in self.calls]

    def __call__(self, script, *args):
        name = pathlib.Path(str(script)).name
        self.calls.append((name,) + tuple(str(a) for a in args))
        self.env.append({k: os.environ.get(k) for k in CHILD_KEYS})
        if self.fail and self.fail[0] == name:
            raise paths.StepFailed(script, 1, self.fail[1])
        if name == "convert.py":
            touch(self.root / "work" / "base" / "stage" / "route_0" / "track.jpk")
        elif name == "build_pikes_location.py":
            touch(self.root / "pikes" / "base" / ARCH)
        elif name == "build_pikes_variant.py":
            src, dst = pathlib.Path(args[0]), pathlib.Path(args[1])
            assert src.is_file(), "read a deleted archive: %s" % src
            touch(dst)
        elif name in ("build_trees.py", "build_forestmap.py", "build_roadside.py", "build_resets.py",
                      "widen_rest.py", "build_lighting.py", "build_frontend_assets.py", "build_gravel.py",
                      "build_data_archive.py"):
            arch = next(pathlib.Path(a) for a in args if str(a).endswith(".nefs"))
            assert arch.is_file(), "read a deleted archive: %s" % arch
            if name == "build_data_archive.py":
                touch(self.root / "pikes_frontend.nefs")
            if name == "build_gravel.py":
                touch(self.root / "pikes" / "usa__pikes_peak_gravel.nefs")
        elif name == "build_rain.py":
            arch, out = pathlib.Path(args[0]), pathlib.Path(args[1])
            assert arch.is_file(), "read a deleted archive: %s" % arch
            touch(out / "tracksplit.pssg")
            touch(out / "route_0" / "routesplit.pssg")
        elif name == "check_objects.py":
            return "OK\n"
        return ""


def fake_extract(dr1, dr2, root, only=None):
    root = pathlib.Path(root)
    if only is None:
        touch(root / "cache" / "dr1_tracksplit.pssg")
    for n in ("screens", "states", "flow"):
        touch(root / "work" / "live_system" / (n + ".bin"), n.encode())
    return []


def fake_menus(live, out):
    out = pathlib.Path(out)
    out.mkdir(parents=True, exist_ok=True)
    for n in ("screens", "states", "flow"):
        (out / (n + ".bin")).write_bytes(b"menu " + n.encode())
    (out / "replace.txt").write_text("; x\r\n", encoding="ascii")
    return {}


class FlowTest(unittest.TestCase):
    """main() with every step stubbed: protocol, order, child environment, clean-up, build-result.json."""

    def build(self, argv=(), fail=None, extract=fake_extract):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        dr1, dr2 = fake_games(t.name)
        root = pathlib.Path(t.name) / "root"
        chain = FakeChain(root, fail)
        with mock.patch.object(build_all, "game_running", return_value=False), \
                mock.patch.object(paths, "run_step", side_effect=chain), \
                mock.patch.object(extract_inputs, "extract_all", side_effect=extract) as ex, \
                mock.patch.object(build_menu, "build", side_effect=fake_menus) as menus, \
                mock.patch.object(build_all, "file_hashes", side_effect=lambda p: {"a/b.xml": "AB"}), \
                mock.patch.object(build_all, "menus_readback", return_value=None):
            code, lines = Run(self)(["--dr1", str(dr1), "--dr2", str(dr2), "--root", str(root)] + list(argv))
        return code, lines, root, chain, ex, menus

    def test_callers_numpy_cpu_setting_is_kept_and_logged(self):
        with mock.patch.dict(os.environ, {"NPY_DISABLE_CPU_FEATURES": "AVX2"}), \
                mock.patch.object(build_all, "numpy_cpu_pin", return_value="AVX2 AVX512F"):
            code, lines, root, chain, ex, menus = self.build()
        self.assertEqual(code, 0, lines)
        self.assertEqual({e["NPY_DISABLE_CPU_FEATURES"] for e in chain.env}, {"AVX2"})
        self.assertFalse([l for l in lines if "NPY_DISABLE" in l])          # stdout stays protocol only
        log = (root / "logs" / "build.log").read_text(encoding="utf-8")
        self.assertIn("NPY_DISABLE_CPU_FEATURES kept as set by the caller: AVX2 (computed pin: AVX2 AVX512F)", log)

    def test_full_build(self):
        code, lines, root, chain, ex, menus = self.build()
        self.assertEqual(code, 0, lines)
        self.assertEqual(lines[:-1], [
            "PROGRESS 1 6 extract inputs",
            "PROGRESS 2 6 base convert", "PROGRESS 2 6 base pack", "PROGRESS 2 6 base location",
            "PROGRESS 3 6 stage resets", "PROGRESS 3 6 stage trees", "PROGRESS 3 6 stage objects",
            "PROGRESS 4 6 frontend assets", "PROGRESS 4 6 frontend catalogue", "PROGRESS 4 6 frontend gravel",
            "PROGRESS 4 6 frontend archive",
            "PROGRESS 5 6 menus build",
            "PROGRESS 6 6 check hashes"])
        self.assertRegex(lines[-1], r"^RESULT ok \d+$")
        # the base step's cache extraction is skipped: the extract step has just done it
        self.assertNotIn("extract_inputs.py", chain.names())
        self.assertEqual([c.kwargs.get("only", c.args[3] if len(c.args) > 3 else None) for c in ex.call_args_list],
                         [None, {"work/live_system/"}])
        # children: deterministic environment, this run's folders
        for env in chain.env:
            self.assertEqual(env, {"PYTHONHASHSEED": "0", "PYTHONUTF8": "1",
                                   "NPY_DISABLE_CPU_FEATURES": build_all.numpy_cpu_pin() or None,
                                   "PIKES_ROOT": str(root),
                                   "PIKES_DR1": env["PIKES_DR1"], "PIKES_DR2": env["PIKES_DR2"]})
            self.assertTrue(env["PIKES_DR1"].endswith("dr1") and env["PIKES_DR2"].endswith("dr2"))
        # lighting reads this run's trees stage; the frontend reads this run's stage archive
        stage = str(root / "pikes" / ARCH)
        trees = str(root / "pikes" / "trees" / ARCH)
        args = {c[0]: c[1:] for c in chain.calls}
        self.assertIn(trees, args["build_lighting.py"])
        self.assertEqual(args["build_frontend_assets.py"], (stage,))
        self.assertEqual(args["build_gravel.py"], (stage,))
        self.assertEqual(args["build_data_archive.py"], (stage,))
        menus.assert_called_once_with(root / "work" / "live_system", root / "menu")
        # intermediates gone, outputs kept
        for gone in ("pikes/base", "pikes/grasscrowd", "pikes/resets", "pikes/trees", "work/base", "cache"):
            self.assertFalse((root / gone).exists(), gone)
        for kept in ("pikes/" + ARCH, "pikes/usa__pikes_peak_gravel.nefs", "pikes_frontend.nefs", "menu/replace.txt",
                     "logs/build.log"):
            self.assertTrue((root / kept).is_file(), kept)
        result = json.loads((root / "build-result.json").read_text(encoding="utf-8"))
        self.assertEqual(set(result), {"stage", "frontend", "gravel", "menus", "files", "seconds", "peak_bytes", "versions"})
        self.assertRegex(result["stage"], r"^[0-9A-F]{64}$")
        self.assertRegex(result["frontend"], r"^[0-9A-F]{64}$")
        self.assertRegex(result["gravel"], r"^[0-9A-F]{64}$")
        self.assertEqual(set(result["menus"]), {"screens.bin", "states.bin", "flow.bin", "replace.txt"})
        self.assertEqual(result["files"], {"stage": {"a/b.xml": "AB"}, "frontend": {"a/b.xml": "AB"},
                                           "gravel": {"a/b.xml": "AB"}})
        self.assertIsInstance(result["seconds"], int)
        self.assertIsInstance(result["peak_bytes"], int)
        self.assertEqual(set(result["versions"]), {"python", "numpy", "pillow", "cryptography"})

    def test_keep_work(self):
        code, lines, root, chain, ex, menus = self.build(["--keep-work"])
        self.assertEqual(code, 0, lines)
        for kept in ("pikes/base", "pikes/grasscrowd", "pikes/resets", "pikes/trees", "work/base", "cache"):
            self.assertTrue((root / kept).exists(), kept)

    def test_menus_only(self):
        code, lines, root, chain, ex, menus = self.build(["--steps", "menus"])
        self.assertEqual(code, 0, lines)
        self.assertEqual(lines[0], "PROGRESS 1 1 menus build")
        self.assertRegex(lines[1], r"^RESULT ok \d+$")
        self.assertEqual(len(lines), 2)
        self.assertEqual(chain.calls, [])
        self.assertEqual(len(ex.call_args_list), 1)
        self.assertFalse((root / "build-result.json").exists())

    def test_base_alone_extracts_its_cache(self):
        code, lines, root, chain, ex, menus = self.build(["--steps", "base"])
        self.assertEqual(code, 0, lines)
        self.assertEqual(chain.names(), ["extract_inputs.py", "convert.py", "pack.py", "build_pikes_location.py"])
        self.assertEqual(lines[0], "PROGRESS 1 1 base cache")

    def test_disk_full_in_a_step(self):
        code, lines, root, chain, ex, menus = self.build(
            fail=("build_trees.py", "Traceback\nOSError: [Errno 28] No space left on device"))
        self.assertEqual(code, 3)
        self.assertTrue(lines[-1].startswith("RESULT fail 3 "), lines[-1])
        self.assertIn("build_trees.py", lines[-1])
        self.assertTrue((root / "pikes" / "resets" / ARCH).is_file(), "kept for diagnosis")
        self.assertIn("No space left on device", (root / "logs" / "build.log").read_text(encoding="utf-8"))

    def test_input_mismatch(self):
        def bad(dr1, dr2, root, only=None):
            raise extract_inputs.InputMismatch("cache/dr2_tracksplit.pssg",
                                               pathlib.Path("locations/usa__usa_rally_01.nefs"), "AA", "BB")
        code, lines, root, chain, ex, menus = self.build(extract=bad)
        self.assertEqual(code, 2)
        self.assertEqual(lines[0], "PROGRESS 1 6 extract inputs")
        self.assertTrue(lines[-1].startswith("RESULT fail 2 "), lines[-1])
        self.assertIn("usa__usa_rally_01.nefs is not stock", lines[-1])
        self.assertEqual(chain.calls, [])


class CheckMenusTest(unittest.TestCase):
    LIVE = {"screens": b"screens live", "states": b"states", "flow": b"flow!"}

    def check(self, replace):
        with tempfile.TemporaryDirectory() as t:
            dr1, dr2 = fake_games(t)
            root = pathlib.Path(t) / "root"
            if replace is not None:
                touch(root / "menu" / "replace.txt", replace.encode("ascii"))
            with mock.patch.object(build_all, "read_live_menus", return_value=dict(self.LIVE)), \
                    mock.patch.object(build_all, "game_running", return_value=True):     # not consulted
                code, lines = Run(self)(["--dr1", str(dr1), "--dr2", str(dr2), "--root", str(root),
                                         "--check-menus"])
            self.assertFalse((root / "logs").exists())
        return code, lines

    def rows(self, **change):
        live = dict(self.LIVE, **change)
        return "; size fnv64 file\r\n" + "".join("%d %016x %s.bin\r\n" % (len(b), build_menu.fnv64(b), n)
                                                 for n, b in live.items())

    def test_ok(self):
        self.assertEqual(self.check(self.rows()), (0, ["MENUS ok"]))

    def test_stale(self):
        self.assertEqual(self.check(self.rows(screens=b"screens from another mod")), (0, ["MENUS stale"]))

    def test_never_built(self):
        self.assertEqual(self.check(None), (0, ["MENUS stale"]))

    def main_check(self, dr1, dr2, root):
        out = io.StringIO()
        with contextlib.redirect_stderr(io.StringIO()), mock.patch.dict(os.environ):   # main() sets PIKES_*
            code = build_all.main(["--dr1", str(dr1), "--dr2", str(dr2), "--root", str(root), "--check-menus"],
                                  out=out)
        return code, out.getvalue().splitlines()

    def test_uses_the_arguments_without_local_config(self):
        """Only the archive read is stubbed: the import of the vendored reader (which resolves paths.DR2) still
        happens, with no paths.local.json and no PIKES_* variables, as on a friend's PC."""
        def read(exe, volume, entry):
            import importlib
            importlib.import_module("extract_nefs")
            self.assertEqual(pathlib.Path(volume), dr2 / "game" / "game_1.dat")
            return self.LIVE[pathlib.PurePosixPath(entry).stem]
        with tempfile.TemporaryDirectory() as t:
            dr1, dr2 = fake_games(t)
            root = pathlib.Path(t) / "root"
            touch(root / "menu" / "replace.txt", self.rows().encode("ascii"))
            with no_local_config(), mock.patch.object(extract_inputs, "exe_nefs_read", side_effect=read):
                self.assertEqual(self.main_check(dr1, dr2, root), (0, ["MENUS ok"]))

    def test_read_failures_stay_in_protocol(self):
        for exc, code in ((SystemExit("DiRT Rally folder not set"), 1), (ValueError("bad header"), 2)):
            with self.subTest(exc=repr(exc)), tempfile.TemporaryDirectory() as t:
                dr1, dr2 = fake_games(t)
                with mock.patch.object(extract_inputs, "exe_nefs_read", side_effect=exc):
                    got, lines = self.main_check(dr1, dr2, pathlib.Path(t) / "root")
                self.assertEqual(got, code)
                self.assertEqual(len(lines), 1, lines)
                self.assertTrue(lines[0].startswith("RESULT fail %d " % code), lines)

    @unittest.skipUnless(REAL_DR2, "game folders not configured")
    def test_real_game_without_local_config(self):
        with tempfile.TemporaryDirectory() as t:
            root = pathlib.Path(t)
            with no_local_config():
                self.assertEqual(self.main_check(REAL_DR1, REAL_DR2, root), (0, ["MENUS stale"]))
                live = build_all.read_live_menus(REAL_DR2)
                touch(root / "menu" / "replace.txt", "".join(
                    "%d %016x %s.bin\r\n" % (len(b), build_menu.fnv64(b), n) for n, b in live.items()).encode())
                self.assertEqual(self.main_check(REAL_DR1, REAL_DR2, root), (0, ["MENUS ok"]))


class RebuildStagesTest(unittest.TestCase):
    """rebuild_pikes' stage functions: paths under root, intermediate archives dropped only after their last read."""

    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = pathlib.Path(t.name)
        env = mock.patch.dict(os.environ, {"PIKES_ROOT": str(self.root)})
        env.start()
        self.addCleanup(env.stop)
        self.chain = FakeChain(self.root)
        run = mock.patch.object(paths, "run_step", side_effect=self.chain)
        run.start()
        self.addCleanup(run.stop)
        self.dropped = []

    def drop(self, name):
        self.dropped.append((name, len(self.chain.calls)))
        import shutil
        shutil.rmtree(self.root / "pikes" / name)

    def test_resets_drops_base_then_grasscrowd(self):
        import rebuild_pikes
        touch(self.root / "pikes" / "base" / ARCH)
        with contextlib.redirect_stdout(io.StringIO()):
            rebuild_pikes.stage_resets(self.root, self.drop)
        names = self.chain.names()
        first_variant = names.index("build_pikes_variant.py") + 1
        self.assertEqual(self.dropped, [("base", first_variant), ("grasscrowd", len(names))])
        self.assertTrue((self.root / "pikes" / "resets" / ARCH).is_file())

    def test_objects_reads_trees_and_writes_out(self):
        import rebuild_pikes
        touch(self.root / "pikes" / "trees" / ARCH)
        out = self.root / "pikes" / ARCH
        with contextlib.redirect_stdout(io.StringIO()):
            rebuild_pikes.stage_objects(self.root, out, self.drop)
        args = {c[0]: c[1:] for c in self.chain.calls}
        self.assertIn(str(self.root / "pikes" / "trees" / ARCH), args["build_lighting.py"])
        self.assertEqual(args["build_pikes_variant.py"][:2], (str(self.root / "pikes" / "trees" / ARCH), str(out)))
        self.assertEqual(self.dropped, [("trees", len(self.chain.calls))])
        rain = self.root / "work" / "rain"                 # stock DR2 road rain on the stage's own road meshes
        self.assertEqual(args["build_rain.py"], (str(self.root / "pikes" / "trees" / ARCH), str(rain)))
        for rel in ("tracksplit.pssg", "route_0/routesplit.pssg"):
            self.assertIn("tracks/locations/usa/pikes_peak/%s=%s" % (rel, rain / rel), args["build_pikes_variant.py"])
        self.assertTrue(out.is_file())

    def test_without_drop_everything_stays(self):
        import rebuild_pikes
        touch(self.root / "pikes" / "resets" / ARCH)
        with contextlib.redirect_stdout(io.StringIO()):
            rebuild_pikes.stage_trees(self.root)
        self.assertTrue((self.root / "pikes" / "resets" / ARCH).is_file())
        self.assertTrue((self.root / "pikes" / "trees" / ARCH).is_file())

    def test_root_must_be_paths_root(self):
        import rebuild_pikes
        with self.assertRaises(ValueError):
            rebuild_pikes.stage_trees(self.root / "elsewhere")


class NumpyPinTest(unittest.TestCase):
    """Task 8: every child numpy runs the baseline code path, whatever SIMD this PC has (spec 5.3)."""

    CODE = ("import numpy._core._multiarray_umath as m; f = m.__cpu_features__; "
            "print(' '.join(n for n in m.__cpu_dispatch__ if f.get(n)))")

    def test_pin_names_only_dispatched_features(self):
        import numpy._core._multiarray_umath as m
        pin = build_all.numpy_cpu_pin().split()
        self.assertEqual(pin, [n for n in m.__cpu_dispatch__ if m.__cpu_features__.get(n)])

    def test_child_numpy_started_with_the_pin_dispatches_nothing(self):
        env = dict(os.environ, NPY_DISABLE_CPU_FEATURES=build_all.numpy_cpu_pin())
        r = subprocess.run([sys.executable, "-W", "error", "-c", self.CODE], env=env, capture_output=True,
                           text=True)
        self.assertEqual((r.returncode, r.stdout.strip()), (0, ""), r.stderr[-1500:])

    def test_main_puts_the_pin_in_the_environment_children_inherit(self):
        with mock.patch.dict(os.environ):
            os.environ.pop("NPY_DISABLE_CPU_FEATURES", None)
            with mock.patch.object(build_all, "numpy_cpu_pin", return_value="AVX2 AVX512F"), \
                    contextlib.redirect_stderr(io.StringIO()):
                build_all.main(["--dr1", "x", "--dr2", "y", "--root", "z"], out=io.StringIO())
            self.assertEqual(os.environ.get("NPY_DISABLE_CPU_FEATURES"), "AVX2 AVX512F")


@unittest.skipUnless(dr2_configured(), "DiRT Rally 2.0 folder not configured (nefs_read needs it)")
class FreshProcessTest(unittest.TestCase):
    """The modules the check step imports late resolve in `python source/build_all.py` (sys.path: source/ only;
    this test process also has source/tools on it)."""

    def test_check_step_imports(self):
        code = ("import sys; sys.path[:] = [p for p in sys.path if not p.rstrip('/\\\\').endswith('tools')]; "
                "sys.path.insert(0, %r); import build_all; build_all.nefs_diff(); from ego_formats import read_xml"
                % str(SRC_DIR))
        env = dict(os.environ, PIKES_DR2=str(paths.DR2))
        with tempfile.TemporaryDirectory() as t:
            r = subprocess.run([sys.executable, "-X", "utf8", "-c", code], cwd=t, env=env, capture_output=True,
                               text=True, encoding="utf-8", errors="replace")
        self.assertEqual(r.returncode, 0, r.stderr[-2000:])


@unittest.skipUnless(dr2_configured(), "DiRT Rally 2.0 folder not configured (the scripts import nefs_read)")
class StageArchiveArgumentTest(unittest.TestCase):
    """The scripts that read the Pikes stage archive read the one they are given (this run's), not the installed one."""

    class Stop(Exception):
        pass

    def opened_by(self, module, attr_owner, attr, argv):
        seen = []

        def spy(path, *a, **k):
            seen.append(pathlib.Path(path))
            raise self.Stop()
        with mock.patch.object(attr_owner, attr, spy), contextlib.redirect_stdout(io.StringIO()):
            with self.assertRaises(self.Stop):
                module.main(argv)
        return seen

    def test_build_lighting(self):
        import build_lighting
        given = pathlib.Path("somewhere") / "trees" / ARCH
        self.assertEqual(self.opened_by(build_lighting, build_lighting, "Arch", ["--force", str(given)]), [given])

    def test_build_frontend_assets(self):
        import build_frontend_assets as bfa
        given = pathlib.Path("somewhere") / ARCH
        self.assertEqual(self.opened_by(bfa, bfa.nefs_read, "Archive", [str(given)]), [given])

    def test_build_data_archive(self):
        import build_data_archive as bda
        with tempfile.TemporaryDirectory() as t:
            given = pathlib.Path(t) / "missing" / ARCH
            with self.assertRaises(FileNotFoundError) as c:
                bda.main([str(given)])
            self.assertEqual(pathlib.Path(c.exception.filename), given)


if __name__ == "__main__":
    unittest.main()
