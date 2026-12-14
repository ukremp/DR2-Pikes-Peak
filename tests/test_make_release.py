import contextlib
import hashlib
import io
import json
import re
import pathlib
import shutil
import subprocess
import tempfile
import unittest
import zipfile

from release import make_release

REPO = pathlib.Path(__file__).resolve().parent.parent
BS = "\\"
# Built from pieces so this file itself passes the lint.
USER_WIN = "C" + ":" + BS + "Users" + BS + "x"
PRIVATE = "janedoe"          # the fixture's private string (the real .lint-private.txt is never read by these tests)
TOP = {"source", "plugin", "pikes_plugin.ini", "README.md", "LICENSE", "THIRD_PARTY_NOTICES.md"}
COPIED = [".gitignore", "README.md", "LICENSE", "THIRD_PARTY_NOTICES.md", "manifest.json",
          "release/runtime.json", "release/reference.json", "release/pikes_plugin.default.ini",
          "installer/src/AppInfo.cs"]


def sha(data):
    return hashlib.sha256(data).hexdigest().upper()


def fake_exe(owner):
    """A stand-in for PikesPeakInstaller.exe: binary, with the manifest URL in UTF-16 as csc stores it."""
    return b"MZ\x90\x00" + b"\0" * 60 + make_release.manifest_url(owner).encode("utf-16-le") + b"\0\0"


def git(root, *args):
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@invalid", "-c", "core.autocrlf=false"]
                          + list(args), cwd=str(root), capture_output=True, check=True).stdout


class Fixture(unittest.TestCase):
    """A temporary copy of the repository's release inputs: a git repository with everything committed."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = pathlib.Path(self._tmp.name)
        listed = subprocess.run(["git", "-c", "core.quotepath=off", "ls-files", "-z", "source"], cwd=str(REPO),
                                capture_output=True, check=True).stdout.decode("utf-8").split("\0")
        for rel in [n for n in listed if n] + COPIED:
            dst = self.root / rel
            dst.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(str(REPO / rel), str(dst))
        make_release.set_owner(self.root, "owner")   # the fixture uses the placeholder owner, whoever the repo names
        (self.root / ".lint-private.txt").write_text("# private strings\n" + PRIVATE + "\n", encoding="utf-8")
        (self.root / "plugin").mkdir()
        self.dll = b"MZ\x90\x00" + b"\0" * 60 + b"Pikes Peak plugin\0" + b"\0" * 32
        (self.root / "plugin" / "xinput9_1_0.dll").write_bytes(self.dll)
        (self.root / "installer" / "bin").mkdir(parents=True)
        self.exe = fake_exe("owner")
        (self.root / "installer" / "bin" / "PikesPeakInstaller.exe").write_bytes(self.exe)
        # things that must stay out of the package
        (self.root / "source" / "legacy").mkdir()
        (self.root / "source" / "legacy" / "old.py").write_text("x = 1\n", encoding="utf-8")
        (self.root / "source" / "__pycache__").mkdir(exist_ok=True)
        (self.root / "source" / "__pycache__" / "a.cpython-312.pyc").write_bytes(b"\0" * 16)
        (self.root / "source" / "Patch-ResetLines.ps1").write_text("# patches game_2_1.dat\n", encoding="utf-8")
        git(self.root, "init", "-q")
        git(self.root, "add", "-A")
        git(self.root, "add", "-f", "source/legacy/old.py", "source/Patch-ResetLines.ps1")   # even if tracked
        git(self.root, "commit", "-q", "-m", "fixture")
        self.manifest_before = (self.root / "manifest.json").read_bytes()

    def tearDown(self):
        self._tmp.cleanup()

    def commit(self):
        git(self.root, "add", "-A")
        git(self.root, "commit", "-q", "-m", "change")

    def run_release(self, *extra):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = make_release.main(["1.2.3", "--root", str(self.root), "--no-build"] + list(extra))
        return code, out.getvalue()

    def zip_path(self):
        return self.root / "dist" / "pikes-peak-1.2.3.zip"

    def zip_names(self):
        with zipfile.ZipFile(str(self.zip_path())) as z:
            return z.namelist()

    def assert_refused(self, *extra, **kw):
        code, out = self.run_release(*extra)
        self.assertNotEqual(code, 0, out)
        if kw.get("text"):
            self.assertIn(kw["text"], out)
        self.assertFalse((self.root / "dist").exists())
        self.assertEqual((self.root / "manifest.json").read_bytes(), self.manifest_before)
        return out


class ContentsTests(Fixture):
    def test_contents(self):
        code, out = self.run_release()
        self.assertEqual(code, 0, out)
        with zipfile.ZipFile(str(self.zip_path())) as z:
            names = z.namelist()
            self.assertEqual({n.split("/")[0] for n in names}, TOP)
            for n in names:
                self.assertNotIn("legacy", n.split("/"))
                self.assertNotIn("__pycache__", n.split("/"))
                self.assertFalse(n.lower().endswith((".nefs", ".bin", ".pyc")), n)
                self.assertNotEqual(n.split("/")[-1].lower(), "patch-resetlines.ps1", n)
            self.assertIn("source/build_all.py", names)
            self.assertIn("plugin/xinput9_1_0.dll", names)
            self.assertEqual(z.read("plugin/xinput9_1_0.dll"), self.dll)
            self.assertEqual(z.read("pikes_plugin.ini"),
                             (self.root / "release" / "pikes_plugin.default.ini").read_bytes())
            self.assertEqual(z.read("README.md"), (self.root / "README.md").read_bytes())
        self.assertEqual((self.root / "dist" / "PikesPeakInstaller.exe").read_bytes(), self.exe)

    def test_same_inputs_same_zip(self):
        self.assertEqual(self.run_release()[0], 0)
        first = self.zip_path().read_bytes()
        self.assertEqual(self.run_release()[0], 0)
        self.assertEqual(self.zip_path().read_bytes(), first)

    def test_untracked_file_not_packaged(self):
        (self.root / "source" / "scratch_notes.py").write_text("x = 2\n", encoding="utf-8")
        code, out = self.run_release()
        self.assertEqual(code, 0, out)
        self.assertNotIn("source/scratch_notes.py", self.zip_names())

    def test_committed_content_packaged(self):
        readme = self.root / "README.md"
        committed = readme.read_bytes()
        p = self.root / "source" / "paths.py"
        p.write_bytes(p.read_bytes() + b"\n")
        self.assert_refused(text="uncommitted")
        git(self.root, "checkout", "--", "source/paths.py")
        code, out = self.run_release()
        self.assertEqual(code, 0, out)
        with zipfile.ZipFile(str(self.zip_path())) as z:
            self.assertEqual(z.read("README.md"), committed)


class ManifestTests(Fixture):
    def test_manifest_hash(self):
        code, out = self.run_release()
        self.assertEqual(code, 0, out)
        m = json.loads((self.root / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(m["mod"]["package_sha256"], sha(self.zip_path().read_bytes()))

    def test_manifest_values(self):
        code, out = self.run_release()
        self.assertEqual(code, 0, out)
        m = json.loads((self.root / "manifest.json").read_text(encoding="utf-8"))
        ref = json.loads((self.root / "release" / "reference.json").read_text(encoding="utf-8"))
        base = "https://github.com/owner/DR2-Pikes-Peak/releases/download/v1.2.3/"
        self.assertEqual(m["schema"], 1)
        self.assertEqual(m["mod"]["version"], "1.2.3")
        self.assertEqual(m["mod"]["package_url"], base + "pikes-peak-1.2.3.zip")
        self.assertEqual(m["mod"]["stage_sha256"], ref["stage_sha256"])
        self.assertEqual(m["mod"]["frontend_sha256"], ref["frontend_sha256"])
        self.assertEqual(m["mod"]["gravel_sha256"], ref["gravel_sha256"])
        # minutes is a slower PC's time (the app says "up to about"), never below the accepted build's own
        self.assertEqual(m["mod"]["minutes"], ref["minutes"])
        self.assertGreaterEqual(ref["minutes"], -(-ref["seconds"] // 60))
        with zipfile.ZipFile(str(self.zip_path())) as z:
            unpacked = sum(i.file_size for i in z.infolist())
        self.assertEqual(m["mod"]["disk_bytes"], ref["peak_bytes"] + ref["output_bytes"] + unpacked)
        self.assertEqual(m["python"], json.loads((self.root / "release" / "runtime.json").read_text(encoding="utf-8")))
        app_version = re.search(r'Version = "([^"]+)"', (self.root / "installer" / "src" / "AppInfo.cs").read_text(
            encoding="utf-8")).group(1)
        self.assertEqual(m["app"], {"version": app_version, "url": base + "PikesPeakInstaller.exe", "sha256": sha(self.exe)})
        self.assertEqual(m["dr2"], {"app_id": 690790, "exe_sha256": ref["dr2_exe_sha256"]})
        self.assertEqual(m["dr1"], {"app_id": 310560})
        self.assertIn(sha(self.dll), m["plugin_sha256"])
        self.assertNotIn("0" * 64, m["plugin_sha256"])

    def test_reference_needs_minutes(self):
        ref_path = self.root / "release" / "reference.json"
        ref = json.loads(ref_path.read_text(encoding="utf-8"))
        ref.pop("minutes", None)
        ref_path.write_text(json.dumps(ref), encoding="utf-8")
        code, out = self.run_release()
        self.assertNotEqual(code, 0, out)
        self.assertIn("minutes", out)

    def test_reference_needs_gravel(self):
        ref_path = self.root / "release" / "reference.json"
        ref = json.loads(ref_path.read_text(encoding="utf-8"))
        ref.pop("gravel_sha256", None)
        ref_path.write_text(json.dumps(ref), encoding="utf-8")
        code, out = self.run_release()
        self.assertNotEqual(code, 0, out)
        self.assertIn("gravel_sha256", out)


class OwnerTests(Fixture):
    def test_owner_rewrites_license_and_app(self):
        # first run: the owner goes into LICENSE and AppInfo.cs; the release waits for them to be committed
        out = self.assert_refused("--owner", "someone", text="commit")
        self.assertIn("Copyright (c) 2026 someone", (self.root / "LICENSE").read_text(encoding="utf-8"))
        self.assertIn(make_release.manifest_url("someone"),
                      (self.root / "installer" / "src" / "AppInfo.cs").read_text(encoding="utf-8"))
        self.commit()
        (self.root / "installer" / "bin" / "PikesPeakInstaller.exe").write_bytes(fake_exe("someone"))
        code, out = self.run_release("--owner", "someone")
        self.assertEqual(code, 0, out)
        m = json.loads((self.root / "manifest.json").read_text(encoding="utf-8"))
        self.assertTrue(m["mod"]["package_url"].startswith("https://github.com/someone/DR2-Pikes-Peak/"))
        self.assertTrue(m["app"]["url"].startswith("https://github.com/someone/DR2-Pikes-Peak/"))
        with zipfile.ZipFile(str(self.zip_path())) as z:
            lic = z.read("LICENSE").decode("utf-8")
        self.assertIn("Copyright (c) 2026 someone", lic)
        self.assertNotIn("2026 owner", lic)

    def test_committed_placeholder_license_refused(self):
        # AppInfo and the exe name the owner, but the committed LICENSE still holds the placeholder
        app = self.root / "installer" / "src" / "AppInfo.cs"
        app.write_text(app.read_text(encoding="utf-8").replace("/owner/", "/someone/"), encoding="utf-8")
        self.commit()
        (self.root / "installer" / "bin" / "PikesPeakInstaller.exe").write_bytes(fake_exe("someone"))
        self.assert_refused("--owner", "someone", text="LICENSE")

    def test_exe_for_another_owner_refused(self):
        for rel in ("LICENSE", "installer/src/AppInfo.cs"):
            p = self.root / rel
            t = p.read_text(encoding="utf-8")
            p.write_text(t.replace("2026 owner", "2026 someone").replace("/owner/", "/someone/"), encoding="utf-8")
        self.commit()
        self.assert_refused("--owner", "someone", text="PikesPeakInstaller.exe")


class LintTests(Fixture):
    def test_lint_blocks(self):
        p = self.root / "source" / "paths.py"
        p.write_text(p.read_text(encoding="utf-8") + "\n# " + USER_WIN + "\n", encoding="utf-8")
        self.commit()
        self.assert_refused(text="LINT")

    def test_private_string_blocks(self):
        p = self.root / "source" / "paths.py"
        p.write_text(p.read_text(encoding="utf-8") + "\n# by JaneDoe\n", encoding="utf-8")
        self.commit()
        self.assert_refused(text="LINT")

    def test_lint_blocks_repo_file(self):
        (self.root / "notes.md").write_text("see " + USER_WIN + "\n", encoding="utf-8")
        self.assert_refused(text="LINT")

    def test_lint_blocks_plugin(self):
        (self.root / "plugin" / "xinput9_1_0.dll").write_bytes(self.dll + USER_WIN.encode("utf-16-le") + b"\0\0")
        self.assert_refused(text="LINT")

    def test_missing_private_list_refused(self):
        (self.root / ".lint-private.txt").unlink()
        self.assert_refused(text=".lint-private.txt")

    def test_empty_private_list_refused(self):
        (self.root / ".lint-private.txt").write_text("# nothing yet\n\n", encoding="utf-8")
        self.assert_refused(text=".lint-private.txt")


if __name__ == "__main__":
    unittest.main()
