"""source/build_menu.py: the Pikes Peak menus build from any game_1.dat (stock, or the owner's modded one)."""
import hashlib
import json
import os
import pathlib
import sys
import tempfile
import unittest

HERE = pathlib.Path(__file__).resolve().parent
POC = HERE.parent
SRC_DIR = POC / "source"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))
import build_menu  # noqa: E402
import extract_inputs  # noqa: E402
import paths  # noqa: E402
from ego_formats import read_xml, write_bin_xml  # noqa: E402

NAMES = ("screens", "states", "flow")
BACKUP_REL = ("_graphics_hints_work", "backup")


def stock_backup():
    try:
        b = paths.DR2.joinpath(*BACKUP_REL)
    except SystemExit:
        return None
    return b if (b / "game_1.dat").is_file() and (b / "dirtrally2.exe").is_file() else None


def sha(b):
    return hashlib.sha256(b).hexdigest().upper()


def replace_rows(out):
    rows = {}
    for ln in (out / "replace.txt").read_text("ascii").splitlines():
        if ln and not ln.startswith(";"):
            size, h, name = ln.split()
            rows[name] = (int(size), h)
    return rows


class StockTest(unittest.TestCase):
    def test_stock(self):
        b = stock_backup()
        if b is None:
            self.skipTest("stock game_1.dat backup absent")
        want = {e["out"]: e["sha256"].upper() for e in extract_inputs.load() if e["out"].startswith("work/live_system/")}
        with tempfile.TemporaryDirectory() as t:
            t = pathlib.Path(t)
            live, out = t / "live", t / "out"
            live.mkdir()
            for n in NAMES:
                data = extract_inputs.exe_nefs_read(b / "dirtrally2.exe", b / "game_1.dat", "system/%s.bin" % n)
                self.assertEqual(sha(data), want["work/live_system/%s.bin" % n], n)   # entries are verify:false
                (live / (n + ".bin")).write_bytes(data)
            report = build_menu.build(live, out)
            rows = replace_rows(out)
            for n in NAMES:
                src = (live / (n + ".bin")).read_bytes()
                self.assertEqual(rows[n + ".bin"], (len(src), "%016x" % build_menu.fnv64(src)))
            screens = (out / "screens.bin").read_bytes()
            text = ET_text(read_xml(screens))
            self.assertIn("tt_stage_select_pikes", text)
            self.assertIn("vehicle_select_pikes", text)
            self.assertNotIn("pikes_peak_select", text)
            states = ET_text(read_xml((out / "states.bin").read_bytes()))
            self.assertNotIn("4170000001", states)
            self.assertIn("4170000002", states)
            self.assertIn("4170000003", states)
            self.assertEqual(json.loads((out / "build-report.json").read_text()), json.loads(json.dumps(report)))


def ET_text(root):
    import xml.etree.ElementTree as ET
    return ET.tostring(root, encoding="unicode")


class OwnerTest(unittest.TestCase):
    def test_owner_modded_identical(self):
        live = POC / "work" / "live_system"
        menu = POC / "menu"
        if not all((live / (n + ".bin")).is_file() and (menu / (n + ".bin")).is_file() for n in NAMES) \
                or not (menu / "replace.txt").is_file():
            self.skipTest("owner's work/live_system or menu absent")
        with tempfile.TemporaryDirectory() as t:
            out = pathlib.Path(t) / "out"
            build_menu.build(live, out)
            for f in [n + ".bin" for n in NAMES] + ["replace.txt", "build-report.json"] + [n + ".decoded.xml" for n in NAMES]:
                if (menu / f).is_file():
                    self.assertEqual((out / f).read_bytes(), (menu / f).read_bytes(), f)
            # the owner's build keeps the unused E4-E9 screen and its state
            self.assertIn("pikes_peak_select", ET_text(read_xml((out / "screens.bin").read_bytes())))


class MissingScreenTest(unittest.TestCase):
    def test_missing_screen_is_named(self):
        live = POC / "work" / "live_system"
        if not (live / "screens.bin").is_file():
            self.skipTest("work/live_system absent")
        root = read_xml((live / "screens.bin").read_bytes())
        for w in root.iter("World"):
            for s in list(w.findall("Screen")):
                if s.get("id") == "tt_stage_select":
                    w.remove(s)
        with tempfile.TemporaryDirectory() as t:
            t = pathlib.Path(t)
            (t / "live").mkdir()
            (t / "live" / "screens.bin").write_bytes(write_bin_xml(root))
            for n in ("states", "flow"):
                (t / "live" / (n + ".bin")).write_bytes((live / (n + ".bin")).read_bytes())
            with self.assertRaises(build_menu.MenuSourceError) as cm:
                build_menu.build(t / "live", t / "out")
            self.assertEqual(str(cm.exception),
                             "menu build: screen tt_stage_select not found in game_1.dat (another menu mod?)")
            self.assertFalse((t / "out" / "replace.txt").exists())


class RoadRowTest(unittest.TestCase):
    def test_road_row(self):
        import paths
        live = paths.ROOT / "work" / "live_system"
        if not (live / "screens.bin").is_file():
            self.skipTest("work/live_system absent")
        root = build_menu.build_screens(read_xml((live / "screens.bin").read_bytes()))
        ss = next(s for s in root.iter("Screen") if s.get("id") == "tt_stage_select_pikes")
        items = {i.get("id"): i for i in ss.find("items")}
        road = items["item_5"]
        self.assertEqual(road.get("glyph"), "smart_set.5.switch")
        combo = next(road.iter("IBComboTextStatic"))
        self.assertEqual(combo.get("data_path"), "pikes_road_index")
        self.assertEqual(combo.get("value_list"), "lng_pikes_road_tarmac;lng_pikes_road_gravel")
        self.assertEqual(next(road.iter("BTextStatic")).get("string"), "lng_pikes_road")
        order = [i.get("id") for i in ss.find("items")]
        self.assertEqual(order.index("item_5"), order.index("item_4") + 1)
        flow = next(ss.find("behaviours").iter("SBScrollableItemFlow"))
        self.assertEqual(flow.text.split(), ["item_1", "item_3", "item_4", "item_5", "apply"])


if __name__ == "__main__":
    unittest.main()
