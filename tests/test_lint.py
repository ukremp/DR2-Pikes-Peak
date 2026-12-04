import io
import contextlib
import pathlib
import subprocess
import tempfile
import unittest

from release import lint

# Built from pieces so this file itself passes the lint.
BS = "\\"
DRIVE_D = "D" + ":" + BS + "Steam" + BS + "x"
SYS = "C" + ":" + BS + "Windows" + BS + "System32" + BS + "D3DCompiler_47.dll"
USER_WIN = "C" + ":" + BS + "Users" + BS + "someone" + BS + "x"
USER_MSYS = "/c/" + "Users" + "/someone/x"


class LintTests(unittest.TestCase):
    def test_drive_path_flagged(self):
        self.assertTrue(lint.scan_text("a.py", 'D1 = r"' + DRIVE_D + '"', []))
        self.assertEqual(lint.scan_text("a.py", 'p = r"' + SYS + '"', []), [])

    def test_user_folder_flagged(self):
        self.assertTrue(lint.scan_text("a.py", USER_WIN, []))
        self.assertTrue(lint.scan_text("a.py", USER_MSYS, []))

    def test_private_string_flagged(self):
        self.assertTrue(lint.scan_text("a.md", "by JaneDoe", ["janedoe"]))
        self.assertEqual(lint.scan_text("a.md", "by someone", ["janedoe"]), [])

    def test_game_magic_flagged(self):
        with tempfile.TemporaryDirectory() as d:
            a = pathlib.Path(d) / "a.bin"
            a.write_bytes(b"PSSG" + b"\0" * 100)
            b = pathlib.Path(d) / "b.bin"
            b.write_bytes(b"\0" * 100 + b"NeFS" + b"\0" * 100)
            c = pathlib.Path(d) / "c.bin"
            c.write_bytes(b"\0" * 300 + b"NeFS")
            self.assertTrue(lint.scan_file(a, []))
            self.assertTrue(lint.scan_file(b, []))
            self.assertEqual(lint.scan_file(c, []), [])

    def test_game_extension_flagged(self):
        with tempfile.TemporaryDirectory() as d:
            for ext in ("nefs", "pssg", "tpk", "ctpk", "heightfield", "grs", "dat"):
                p = pathlib.Path(d) / ("x." + ext)
                p.write_bytes(b"hello")
                self.assertTrue(lint.scan_file(p, []), ext)
            ok = pathlib.Path(d) / "x.txt"
            ok.write_bytes(b"hello")
            self.assertEqual(lint.scan_file(ok, []), [])

    def test_large_file_flagged(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "big.txt"
            p.write_bytes(b"a" * (6 * 1024 * 1024))
            self.assertTrue(lint.scan_file(p, []))

    def test_binary_scanned_ascii_and_utf16(self):
        head = b"MZ\x90\x00" + b"\0" * 60
        with tempfile.TemporaryDirectory() as d:
            def scan(body, private=()):
                p = pathlib.Path(d) / "x.dll"
                p.write_bytes(head + body + b"\0" * 8)
                return lint.scan_file(p, list(private))
            for s in (USER_WIN, DRIVE_D):
                self.assertTrue(scan(s.encode("ascii")), s)
                self.assertTrue(scan(s.encode("utf-16-le")), s)
                self.assertTrue(scan(b"\0" + s.encode("utf-16-le")), "odd offset " + s)
            self.assertTrue(scan("by JaneDoe".encode("utf-16-le"), ["janedoe"]))
            self.assertTrue(scan(b"by JaneDoe", ["janedoe"]))
            # IL bytes that merely look like a drive (ldstr r, then ':/'), and the System32 path, are fine
            self.assertEqual(scan(b"\x02r:/\x00p\x11\x04"), [])
            self.assertEqual(scan(SYS.encode("utf-16-le")), [])
            self.assertEqual(scan(b"Pikes Peak plugin"), [])

    def test_scan_bytes_matches_scan_file(self):
        self.assertTrue(lint.scan_bytes("source/x.nefs", b"hello", []))
        self.assertTrue(lint.scan_bytes("a.txt", USER_WIN.encode("ascii"), []))
        self.assertTrue(lint.scan_bytes("a.dll", b"MZ\0\0" + "by JaneDoe".encode("utf-16-le"), ["janedoe"]))
        self.assertEqual(lint.scan_bytes("a.txt", b"hello", []), [])

    def test_load_private_from_path(self):
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "p.txt"
            self.assertEqual(lint.load_private(p), [])
            p.write_text("# comment\n\n JaneDoe \n", encoding="utf-8")
            self.assertEqual(lint.load_private(p), ["JaneDoe"])

    def test_literal_key_flagged(self):
        bad = 'k = bytes.fromhex("' + "ab" * 16 + '")'
        good = "k = bytes.fromhex(h[0x24:0x64].decode())"
        with tempfile.TemporaryDirectory() as d:
            p = pathlib.Path(d) / "k.py"
            p.write_text(bad, encoding="utf-8")
            self.assertTrue(lint.scan_file(p, []))
            q = pathlib.Path(d) / "g.py"
            q.write_text(good, encoding="utf-8")
            self.assertEqual(lint.scan_file(q, []), [])


class GitModeTests(unittest.TestCase):
    def _repo(self, d):
        root = pathlib.Path(d)
        subprocess.run(["git", "init", "-q", str(root)], check=True)
        name = root / "é.py"
        name.write_text('D1 = r"' + DRIVE_D + '"', encoding="utf-8")
        subprocess.run(["git", "add", "-A"], cwd=str(root), check=True)
        return root

    def _run(self, root, argv):
        old = (lint.ROOT, lint.PRIVATE_FILE)
        lint.ROOT, lint.PRIVATE_FILE = root, root / "none.txt"
        out = io.StringIO()
        try:
            with contextlib.redirect_stdout(out):
                code = lint.main(argv)
        finally:
            lint.ROOT, lint.PRIVATE_FILE = old
        return code, out.getvalue()

    def test_non_ascii_staged_name_flagged(self):
        with tempfile.TemporaryDirectory() as d:
            root = self._repo(d)
            code, out = self._run(root, ["--staged"])
            self.assertEqual(code, 1)
            self.assertIn("drive path", out)

    def test_non_ascii_listed_name_flagged(self):
        with tempfile.TemporaryDirectory() as d:
            root = self._repo(d)
            code, out = self._run(root, [str(root)])
            self.assertEqual(code, 1)
            self.assertIn("drive path", out)

    def test_missing_path_fails(self):
        with tempfile.TemporaryDirectory() as d:
            root = self._repo(d)
            code, out = self._run(root, [str(root / "nope")])
            self.assertNotEqual(code, 0)
            self.assertIn("not found", out)

    def test_option_like_argument_fails(self):
        with tempfile.TemporaryDirectory() as d:
            root = self._repo(d)
            code, out = self._run(root, ["--staged", "foo"])
            self.assertEqual(code, 2)


class AllowlistTests(unittest.TestCase):
    FAKE = "D" + ":" + BS + BS + "SteamLibrary"
    OTHER = "D" + ":" + BS + "Steam" + BS + "x"

    def test_allowed_string_passes(self):
        self.assertEqual(lint.scan_text("a.cs", 'x = "' + self.FAKE + '";', [], [self.FAKE]), [])

    def test_other_drive_path_still_fails(self):
        text = 'x = "' + self.FAKE + '"; y = "' + self.OTHER + '";'
        self.assertTrue(lint.scan_text("a.cs", text, [], [self.FAKE]))

    def test_private_string_still_flagged(self):
        text = 'x = "' + self.FAKE + '" janedoe'
        self.assertTrue(lint.scan_text("a.cs", text, ["janedoe"], [self.FAKE]))
        self.assertTrue(lint.scan_text("a.cs", self.FAKE, [self.FAKE], [self.FAKE]))

    def test_longer_path_with_allowed_prefix_fails(self):
        text = 'x = "' + self.FAKE + BS + BS + 'steamapps"'
        self.assertTrue(lint.scan_text("a.cs", text, [], [self.FAKE]))
        single = "D" + ":" + BS + "SteamLibrary" + BS + "steamapps"
        self.assertTrue(lint.scan_text("a.cs", single, [], ["D" + ":" + BS + "SteamLibrary"]))

    def test_escaped_vdf_line_passes(self):
        line = '\t"path"\t\t"' + self.FAKE + '"'
        self.assertEqual(lint.scan_text("a.vdf", line, [], [self.FAKE]), [])

    def test_allowed_string_with_space_passes(self):
        a = "E" + ":" + BS + "Steam Library"
        self.assertEqual(lint.scan_text("a.cs", '@"' + a + '"', [], [a]), [])

    def test_committed_allowlist_loads(self):
        allow = lint.load_allow()
        self.assertTrue(allow)
        self.assertEqual(len(allow), len(set(allow)))
        self.assertTrue(any(BS + BS in a for a in allow))


if __name__ == "__main__":
    unittest.main()
