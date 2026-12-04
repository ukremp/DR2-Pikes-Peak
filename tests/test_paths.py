import json
import pathlib
import sys
import tempfile
import unittest

from release import lint

SRC_DIR = pathlib.Path(__file__).resolve().parent.parent / "source"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))
import paths  # noqa: E402


def local_file(tmp, data):
    f = pathlib.Path(tmp) / "paths.local.json"
    f.write_text(json.dumps(data), encoding="utf-8")
    return f


class PathsTests(unittest.TestCase):
    def test_env_wins(self):
        with tempfile.TemporaryDirectory() as t:
            f = local_file(t, {"dr1": "a1", "dr2": "a2", "root": "ar"})
            r = paths.resolve({"PIKES_DR1": "e1", "PIKES_DR2": "e2", "PIKES_ROOT": "er"}, f)
            self.assertEqual(r["DR1"], pathlib.Path("e1"))
            self.assertEqual(r["DR2"], pathlib.Path("e2"))
            self.assertEqual(r["ROOT"], pathlib.Path("er"))

    def test_local_file(self):
        with tempfile.TemporaryDirectory() as t:
            f = local_file(t, {"dr1": "a1", "dr2": "a2", "root": "ar"})
            r = paths.resolve({}, f)
            self.assertEqual((r["DR1"], r["DR2"], r["ROOT"]),
                             (pathlib.Path("a1"), pathlib.Path("a2"), pathlib.Path("ar")))

    def test_missing_dr1_message(self):
        with tempfile.TemporaryDirectory() as t:
            with self.assertRaises(SystemExit) as c:
                paths.resolve({"PIKES_DR2": "e2"}, pathlib.Path(t) / "none.json")
            self.assertIn("PIKES_DR1", str(c.exception))
            with self.assertRaises(SystemExit) as c:
                paths.resolve({"PIKES_DR1": "e1"}, pathlib.Path(t) / "none.json")
            self.assertIn("PIKES_DR2", str(c.exception))

    def test_root_default(self):
        with tempfile.TemporaryDirectory() as t:
            r = paths.resolve({"PIKES_DR1": "e1", "PIKES_DR2": "e2"}, pathlib.Path(t) / "none.json")
            self.assertEqual(r["ROOT"], paths.SRC.parent)

    def test_non_ascii_root(self):
        with tempfile.TemporaryDirectory() as t:
            root = pathlib.Path(t) / "\u0418\u0433\u0440\u044b Steam"
            root.mkdir()
            r = paths.resolve({"PIKES_DR1": "e1", "PIKES_DR2": "e2", "PIKES_ROOT": str(root)},
                              pathlib.Path(t) / "none.json")
            self.assertEqual(r["ROOT"], root)
            script = pathlib.Path(t) / "step.py"
            script.write_text("import pathlib\npathlib.Path.cwd().joinpath('ok.txt').write_text('x')\n"
                              "print('done')\n", encoding="utf-8")
            old = paths.os.environ.get("PIKES_ROOT")
            paths.os.environ["PIKES_ROOT"] = str(root)
            try:
                out = paths.run_step(script)
            finally:
                if old is None:
                    del paths.os.environ["PIKES_ROOT"]
                else:
                    paths.os.environ["PIKES_ROOT"] = old
            self.assertTrue((root / "ok.txt").exists())
            self.assertIn("done", out)

    def test_step_failed(self):
        with tempfile.TemporaryDirectory() as t:
            script = pathlib.Path(t) / "bad.py"
            script.write_text("import sys\nprint('boom')\nsys.exit(3)\n", encoding="utf-8")
            with self.assertRaises(paths.StepFailed) as c:
                paths.run_step(script)
            self.assertEqual(c.exception.returncode, 3)
            self.assertIn("boom", c.exception.tail)

    def test_isolated_child_finds_its_sibling_modules(self):
        """The embeddable runtime (python312._pth) never puts the script's folder on sys.path, like -P /
        PYTHONSAFEPATH=1. run_step must start every child as plain `python script.py` would: the script's folder first
        on sys.path, sys.argv = [script, *args], __name__ == "__main__", exit codes kept."""
        from unittest import mock
        with tempfile.TemporaryDirectory() as t:
            folder = pathlib.Path(t) / "steps"
            folder.mkdir()
            (folder / "sibling_module.py").write_text("VALUE = 42\n", encoding="utf-8")
            script = folder / "step.py"
            script.write_text(
                "import sys, pathlib\n"
                "import sibling_module\n"
                "if __name__ == '__main__':\n"
                "    print('value', sibling_module.VALUE, sys.argv[1:])\n"
                "    print('first', pathlib.Path(sys.path[0]).resolve() == pathlib.Path(__file__).resolve().parent)\n"
                "    print('argv0', pathlib.Path(sys.argv[0]).name)\n"
                "    if sys.argv[1] == 'exit':\n"
                "        sys.exit(int(sys.argv[2]))\n"
                "    if sys.argv[1] == 'message':\n"
                "        sys.exit('stopped: ' + sys.argv[2])\n", encoding="utf-8")
            with mock.patch.dict(paths.os.environ, {"PYTHONSAFEPATH": "1", "PIKES_ROOT": t}):
                out = paths.run_step(script, "go", "x y")
                self.assertIn("value 42 ['go', 'x y']", out)
                self.assertIn("first True", out)
                self.assertIn("argv0 step.py", out)
                with self.assertRaises(paths.StepFailed) as c:
                    paths.run_step(script, "exit", "3")
                self.assertEqual(c.exception.returncode, 3)
                with self.assertRaises(paths.StepFailed) as c:
                    paths.run_step(script, "message", "why")
                self.assertEqual(c.exception.returncode, 1)
                self.assertIn("stopped: why", c.exception.tail)
            if (paths.SRC / "tools" / "trace_inputs.py").exists():    # the traced path too
                trace = pathlib.Path(t) / "trace"
                with mock.patch.dict(paths.os.environ, {"PYTHONSAFEPATH": "1", "PIKES_ROOT": t,
                                                        "PIKES_TRACE_DIR": str(trace)}):
                    out = paths.run_step(script, "go", "x y")
                self.assertIn("value 42 ['go', 'x y']", out)
                self.assertTrue((trace / "step.json").is_file())

    def test_trace_needs_tool(self):
        if (paths.SRC / "tools" / "trace_inputs.py").exists():
            self.skipTest("trace tool present")
        with tempfile.TemporaryDirectory() as t:
            script = pathlib.Path(t) / "ok.py"
            script.write_text("print(1)\n", encoding="utf-8")
            old = paths.os.environ.get("PIKES_TRACE_DIR")
            paths.os.environ["PIKES_TRACE_DIR"] = t
            try:
                with self.assertRaises(SystemExit):
                    paths.run_step(script)
            finally:
                if old is None:
                    del paths.os.environ["PIKES_TRACE_DIR"]
                else:
                    paths.os.environ["PIKES_TRACE_DIR"] = old

    def test_no_drive_paths_in_source(self):
        self.assertEqual(lint.main(["source"]), 0)


if __name__ == "__main__":
    unittest.main()
