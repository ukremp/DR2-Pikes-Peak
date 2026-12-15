import contextlib
import hashlib
import io
import json
import pathlib
import tempfile
import unittest

from release import check_release

BASE = "https://github.com/owner/DR2-Pikes-Peak/releases/download/v1.2.3/"
EXE = b"MZ app bytes"
ZIP = b"PK zip bytes"


def sha(data):
    return hashlib.sha256(data).hexdigest().upper()


def manifest(app_url=BASE + "PikesPeakInstaller.exe", zip_url=BASE + "pikes-peak-1.2.3.zip", version="1.2.3"):
    return {"schema": 1,
            "app": {"version": "1.1.0", "url": app_url, "sha256": sha(EXE)},
            "mod": {"version": version, "package_url": zip_url, "package_sha256": sha(ZIP)}}


class FakeWeb:
    """fetch(url) -> bytes for the URLs it holds, else the 404 urllib would raise."""

    def __init__(self, files):
        self.files, self.asked = dict(files), []

    def __call__(self, url):
        self.asked.append(url)
        if url not in self.files:
            raise check_release.FetchError("HTTP Error 404: Not Found")
        return self.files[url]


def published():
    return FakeWeb({BASE + "PikesPeakInstaller.exe": EXE, BASE + "pikes-peak-1.2.3.zip": ZIP})


class Check(unittest.TestCase):
    def test_published_release_passes(self):
        web = published()
        self.assertEqual(check_release.check(manifest(), web), [])
        self.assertEqual(sorted(web.asked), sorted([BASE + "PikesPeakInstaller.exe", BASE + "pikes-peak-1.2.3.zip"]))

    def test_missing_files_are_reported_with_the_tag_to_use(self):
        # the 1.2.0 case: the release was tagged v.1.2.0, so v1.2.0/... answers 404
        problems = check_release.check(manifest(), FakeWeb({}))
        self.assertEqual(len(problems), 2)
        for p in problems:
            self.assertIn("404", p)
            self.assertIn("v1.2.3", p)

    def test_wrong_bytes_are_reported(self):
        web = FakeWeb({BASE + "PikesPeakInstaller.exe": EXE, BASE + "pikes-peak-1.2.3.zip": b"an older zip"})
        problems = check_release.check(manifest(), web)
        self.assertEqual(len(problems), 1)
        self.assertIn("pikes-peak-1.2.3.zip", problems[0])
        self.assertIn(sha(ZIP), problems[0])
        self.assertIn(sha(b"an older zip"), problems[0])

    def test_url_on_another_tag_is_refused_without_downloading(self):
        other = "https://github.com/owner/DR2-Pikes-Peak/releases/download/v.1.2.3/pikes-peak-1.2.3.zip"
        web = published()
        web.files[other] = ZIP
        problems = check_release.check(manifest(zip_url=other), web)
        self.assertEqual(len(problems), 1)
        self.assertIn("v1.2.3", problems[0])
        self.assertNotIn(other, web.asked)

    def test_latest_url_is_refused(self):
        latest = "https://github.com/owner/DR2-Pikes-Peak/releases/latest/download/pikes-peak-1.2.3.zip"
        problems = check_release.check(manifest(zip_url=latest), published())
        self.assertEqual(len(problems), 1)
        self.assertIn("v1.2.3", problems[0])

    def test_incomplete_manifest_is_refused(self):
        m = manifest()
        del m["app"]["sha256"]
        problems = check_release.check(m, published())
        self.assertTrue(problems)
        self.assertIn("app.sha256", problems[0])


class NextSteps(unittest.TestCase):
    def test_make_release_prints_the_exact_tag_and_the_check(self):
        from release import make_release
        text = "\n".join(make_release.next_steps("1.2.3", "owner"))
        self.assertIn("gh release create v1.2.3 dist/pikes-peak-1.2.3.zip dist/PikesPeakInstaller.exe", text)
        self.assertIn("--repo owner/DR2-Pikes-Peak", text)
        self.assertIn("release/check_release.py", text)
        # the tag make_release prints is the one its manifest URLs use
        self.assertTrue(make_release.download_url("owner", "1.2.3", "x").startswith(BASE[:-len("v1.2.3/")] + "v1.2.3/"))


class Main(unittest.TestCase):
    def run_main(self, argv, web):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = check_release.main(argv, fetch=web)
        return code, out.getvalue()

    def test_reads_the_manifest_file_and_exits_by_result(self):
        with tempfile.TemporaryDirectory() as d:
            path = pathlib.Path(d) / "manifest.json"
            path.write_text(json.dumps(manifest()), encoding="utf-8")
            code, out = self.run_main(["--manifest", str(path)], published())
            self.assertEqual(code, 0, out)
            self.assertIn("ok", out)
            code, out = self.run_main(["--manifest", str(path)], FakeWeb({}))
            self.assertEqual(code, 1)
            self.assertIn("404", out)

    def test_unreadable_manifest_fails(self):
        with tempfile.TemporaryDirectory() as d:
            code, out = self.run_main(["--manifest", str(pathlib.Path(d) / "none.json")], published())
            self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
