"""source/extract_inputs.py: every build input extracted by a script (source/inputs.json)."""
import hashlib
import json
import pathlib
import sys
import tempfile
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
POC = HERE.parent
SRC_DIR = POC / "source"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))
import paths  # noqa: E402

INPUTS = SRC_DIR / "inputs.json"
KEYS = {"out", "game", "source", "entry", "method", "params", "sha256"}
BACKUP = pathlib.PurePosixPath("_graphics_hints_work/backup")   # the owner's untouched game_1.dat (read only)


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 24), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def hexdigest(b):
    return hashlib.sha256(b).hexdigest().upper()


def games():
    """The configured game folders (environment / paths.local.json) when both games are there."""
    try:
        dr1, dr2 = paths.DR1, paths.DR2
    except SystemExit:
        return None, None
    if (dr1 / "drt.exe").is_file() and (dr2 / "dirtrally2.exe").is_file():
        return dr1, dr2
    return None, None


DR1, DR2 = games()
OWNER = (POC / "art_dr1").is_dir() and (POC / "work" / "dr2files").is_dir()   # the owner's hand-made copies


def entry(out, source, data, game="dr2", **kw):
    e = dict(out=out, game=game, source=source, entry=None, method="copy", params={}, sha256=hexdigest(data))
    e.update(kw)
    return e


def write_inputs(folder, entries):
    p = pathlib.Path(folder) / "inputs.json"
    p.write_text(json.dumps(entries), encoding="utf-8")
    return p


class InputsFileTest(unittest.TestCase):
    def test_well_formed(self):
        import extract_inputs
        entries = json.loads(INPUTS.read_text(encoding="utf-8"))
        self.assertTrue(entries)
        outs = [e["out"] for e in entries]
        self.assertEqual(len(outs), len(set(outs)))
        for e in entries:
            with self.subTest(out=e.get("out")):
                self.assertLessEqual(KEYS, set(e))
                self.assertIn(e["game"], ("dr1", "dr2"))
                self.assertIn(e["method"], extract_inputs.METHODS)
                self.assertRegex(e["sha256"], r"^[0-9A-F]{64}$")
                self.assertIsInstance(e["params"], dict)
                for k in ("out", "source"):
                    v = e[k]
                    self.assertFalse("\\" in v or ":" in v or v.startswith("/") or ".." in v.split("/"), v)


class SmallInputsTest(unittest.TestCase):
    """extract_all on a temporary inputs.json and temporary game folders (no game files needed)."""

    def setUp(self):
        import extract_inputs
        self.m = extract_inputs
        self.tmp = tempfile.TemporaryDirectory()
        t = pathlib.Path(self.tmp.name)
        self.dr1, self.dr2, self.root = t / "dr1", t / "dr2", t / "root"
        self.good = b"<stock>" + bytes(range(256)) + b"</stock>"
        self.src = self.dr2 / "locations" / "small.xml"
        self.src.parent.mkdir(parents=True)
        self.src.write_bytes(self.good)
        self.entries = [entry("work/small/a.xml", "locations/small.xml", self.good),
                        entry("work/other/b.xml", "missing.xml", b"x", game="dr1")]
        patcher = mock.patch.object(extract_inputs, "INPUTS", write_inputs(t, self.entries))
        patcher.start()
        self.addCleanup(patcher.stop)
        self.addCleanup(self.tmp.cleanup)

    def test_mismatch_names_game_file(self):
        b = bytearray(self.good)
        b[100] ^= 1                                          # one byte changed
        self.src.write_bytes(bytes(b))
        with self.assertRaises(self.m.InputMismatch) as cm:
            self.m.extract_all(self.dr1, self.dr2, self.root, only={"work/small/a.xml"})
        e = cm.exception
        self.assertIn(str(self.src), str(e))
        self.assertIn("is not stock", str(e))
        self.assertEqual((e.out, e.expected, e.actual), ("work/small/a.xml", hexdigest(self.good), hexdigest(bytes(b))))
        self.assertFalse((self.root / "work/small/a.xml").exists())

    def test_missing_game_file_is_named(self):
        with self.assertRaises(self.m.InputMismatch) as cm:
            self.m.extract_all(self.dr1, self.dr2, self.root, only={"work/other/b.xml"})
        self.assertIn(str(self.dr1 / "missing.xml"), str(cm.exception))
        self.assertIn("not found", str(cm.exception))
        self.assertIsNone(cm.exception.actual)

    def test_unreadable_game_file_is_named(self):
        import zlib
        self.entries[0]["params"] = {"gunzip": True}                # the stock file is not gzip: cannot be read
        with mock.patch.object(self.m, "INPUTS", write_inputs(self.tmp.name, self.entries)):
            with self.assertRaises(self.m.InputMismatch) as cm:
                self.m.extract_all(self.dr1, self.dr2, self.root, only={"work/small/a.xml"})
        self.assertIn(str(self.src), str(cm.exception))
        self.assertIn("is not stock", str(cm.exception))
        self.assertIn("unreadable", str(cm.exception))
        self.assertIsNone(cm.exception.actual)
        self.assertIsInstance(cm.exception.__cause__, zlib.error)
        self.assertFalse((self.root / "work/small/a.xml").exists())

    def test_only_selects_by_out_and_prefix(self):
        want = [self.root / "work/small/a.xml"]
        self.assertEqual(self.m.extract_all(self.dr1, self.dr2, self.root, only={"work/small/"}), want)
        self.assertEqual(self.m.extract_all(self.dr1, self.dr2, self.root, only={"work/small/a.xml"}), want)
        self.assertEqual((self.root / "work/small/a.xml").read_bytes(), self.good)
        self.assertEqual(self.m.extract_all(self.dr1, self.dr2, self.root, only={"work/sm"}), [])

    def test_unverified_entry_takes_any_version(self):
        self.entries[0]["verify"] = False
        self.src.write_bytes(b"a menu mod's version")
        with mock.patch.object(self.m, "INPUTS", write_inputs(self.tmp.name, self.entries)):
            got = self.m.extract_all(self.dr1, self.dr2, self.root, only={"work/small/"})
        self.assertEqual(got[0].read_bytes(), b"a menu mod's version")


@unittest.skipUnless(DR1 and OWNER, "game folders or the owner's hand-made inputs absent")
class GoldenTest(unittest.TestCase):
    def test_matches_hand_made(self):
        """Every entry extracts to its sha256 and to the owner's existing copy (when the owner still has one)."""
        import extract_inputs
        entries = extract_inputs.load()
        with tempfile.TemporaryDirectory() as t:
            root = pathlib.Path(t)
            got = extract_inputs.extract_all(DR1, DR2, root)
            self.assertEqual(got, [root / e["out"] for e in entries])
            for e in entries:
                with self.subTest(out=e["out"]):
                    h = sha256(root / e["out"])
                    if e.get("verify", True):
                        self.assertEqual(h, e["sha256"])
                    own = POC / e["out"]
                    if own.exists() and not e.get("approximate"):
                        self.assertEqual(h, sha256(own), "differs from the owner's copy")

    def test_only_live_system(self):
        import extract_inputs
        with tempfile.TemporaryDirectory() as t:
            got = extract_inputs.extract_all(DR1, DR2, pathlib.Path(t), only={"work/live_system/"})
            self.assertEqual(sorted(p.name for p in got), ["flow.bin", "screens.bin", "states.bin"])

    @unittest.skipUnless(DR2 and (DR2 / BACKUP / "game_1.dat").is_file(), "untouched game_1.dat backup absent")
    def test_unverified_entries_record_stock_bytes(self):
        """verify: false entries (the menus) hold the SHA-256 of the stock game_1.dat's bytes."""
        import extract_inputs
        bk = DR2 / BACKUP
        for e in extract_inputs.load():
            if e.get("verify", True):
                continue
            with self.subTest(out=e["out"]):
                self.assertEqual(e["method"], "exe_nefs")
                d = extract_inputs.exe_nefs_read(bk / "dirtrally2.exe", bk / pathlib.PurePosixPath(e["source"]).name,
                                                 e["entry"])
                self.assertEqual(hexdigest(d), e["sha256"])

    def test_get_dr2_names_files_like_before(self):
        import extract_inputs
        with tempfile.TemporaryDirectory() as t:
            got = extract_inputs.get_dr2(DR2, pathlib.Path(t), ["catalogues/base.ctpk"])
            self.assertEqual([p.name for p in got], ["game_1.dat__catalogues__base.ctpk"])
            self.assertEqual(sha256(got[0]), sha256(POC / "work" / "dr2files" / got[0].name))


if __name__ == "__main__":
    unittest.main()
