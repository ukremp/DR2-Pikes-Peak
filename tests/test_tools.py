import json
import os
import pathlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
POC = HERE.parent
SRC_DIR = POC / "source"
for p in (SRC_DIR, SRC_DIR / "tools"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))
import paths  # noqa: E402

FRONTEND = POC / "pikes_frontend.nefs"
FRONTEND_E5 = POC / "work" / "pikes_frontend.E5.nefs"


@unittest.skipUnless(FRONTEND.exists(), "golden frontend archive absent")
class DiffTests(unittest.TestCase):
    def test_diff_identical(self):
        import nefs_diff
        d = nefs_diff.diff(FRONTEND, FRONTEND)
        self.assertEqual((d["only_a"], d["only_b"], d["changed"]), ([], [], []))
        self.assertGreater(d["same"], 0)

    @unittest.skipUnless(FRONTEND_E5.exists(), "golden E5 archive absent")
    def test_diff_changed(self):
        import nefs_diff
        d = nefs_diff.diff(FRONTEND, FRONTEND_E5)
        self.assertTrue(d["changed"])
        self.assertEqual(d["changed"], sorted(d["changed"]))


def run_traced(t, body, out_name="out.json", *args):
    import subprocess
    script = pathlib.Path(t) / "step.py"
    script.write_text(body, encoding="utf-8")
    out = pathlib.Path(t) / out_name
    tool = SRC_DIR / "tools" / "trace_inputs.py"
    r = subprocess.run([sys.executable, "-X", "utf8", str(tool), str(out), str(script), *args],
                       capture_output=True, text=True, cwd=t)
    return r, out


class TraceTests(unittest.TestCase):
    def test_trace_records_reads_only(self):
        with tempfile.TemporaryDirectory() as t:
            a = pathlib.Path(t) / "a.txt"
            b = pathlib.Path(t) / "b.txt"
            a.write_text("hello", encoding="utf-8")
            r, out = run_traced(t, "import pathlib\nx = pathlib.Path(%r).read_text()\n"
                                   "pathlib.Path(%r).write_text(x)\n" % (str(a), str(b)))
            self.assertEqual(r.returncode, 0, r.stderr)
            reads = json.loads(out.read_text(encoding="utf-8"))["reads"]
            self.assertEqual(reads, [{"path": str(a.resolve()), "bytes": 5}])
            self.assertTrue(b.exists())

    def test_trace_stderr_pristine(self):
        with tempfile.TemporaryDirectory() as t:
            r, out = run_traced(t, "print('hi')\n")
            self.assertEqual(r.returncode, 0)
            self.assertEqual(r.stderr, "")

    def test_trace_argv_and_systemexit(self):
        with tempfile.TemporaryDirectory() as t:
            a = pathlib.Path(t) / "a.txt"
            a.write_bytes(b"123")
            r, out = run_traced(t, "import sys\nopen(%r, 'rb').read()\nprint(sys.argv[1:])\nsys.exit(4)\n"
                                % str(a), "out.json", "x", "y")
            self.assertEqual(r.returncode, 4)
            self.assertIn("['x', 'y']", r.stdout)
            reads = json.loads(out.read_text(encoding="utf-8"))["reads"]
            self.assertEqual([x["path"] for x in reads], [str(a.resolve())])

    def test_trace_merges(self):
        with tempfile.TemporaryDirectory() as t:
            a = pathlib.Path(t) / "a.txt"
            c = pathlib.Path(t) / "c.txt"
            a.write_text("1")
            c.write_text("22")
            run_traced(t, "open(%r).read()\n" % str(a))
            r, out = run_traced(t, "open(%r).read()\nopen(%r).read()\n" % (str(c), str(a)))
            reads = json.loads(out.read_text(encoding="utf-8"))["reads"]
            self.assertEqual(sorted(x["path"] for x in reads), sorted([str(a.resolve()), str(c.resolve())]))


class RunStepTraceTests(unittest.TestCase):
    def test_run_step_traces(self):
        with tempfile.TemporaryDirectory() as t, tempfile.TemporaryDirectory() as tr:
            data = pathlib.Path(t) / "data.bin"
            data.write_bytes(b"abcd")
            script = pathlib.Path(t) / "mystep.py"
            script.write_text("open(%r, 'rb').read()\nprint('ok')\n" % str(data), encoding="utf-8")
            old = os.environ.get("PIKES_TRACE_DIR")
            os.environ["PIKES_TRACE_DIR"] = tr
            try:
                out = paths.run_step(script)
            finally:
                if old is None:
                    del os.environ["PIKES_TRACE_DIR"]
                else:
                    os.environ["PIKES_TRACE_DIR"] = old
            self.assertIn("ok", out)
            j = json.loads((pathlib.Path(tr) / "mystep.json").read_text(encoding="utf-8"))
            self.assertIn(str(data.resolve()), [x["path"] for x in j["reads"]])


if __name__ == "__main__":
    unittest.main()
