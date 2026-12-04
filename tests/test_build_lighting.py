"""source/build_lighting.py: the three lighting files Pikes borrows, all from stock game files."""
import pathlib
import re
import sys
import unittest
from unittest import mock

HERE = pathlib.Path(__file__).resolve().parent
POC = HERE.parent
SRC_DIR = POC / "source"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))
import paths  # noqa: E402

try:
    DR2 = paths.DR2
except SystemExit:
    DR2 = None
NE = DR2 / "locations" / "usa__usa_rally_01.nefs" if DR2 else None
ACCEPTED = POC / "work" / "lighting"                         # the owner's accepted outputs (objects21)
PIKES = POC / "pikes" / "usa__pikes_peak.nefs"               # read only: Pikes' own sun directions
NAMES = ("sunset_dry", "dusk_wet", "night_wet")

WET = (b'<?xml version="1.0" encoding="UTF-8" ?>\r\n<!-- auto generated lighting settings file -->\r\n'
       b'<sky_lighting>\r\n\t<param skyRotationAngle="-143.00000" />\r\n\t<param  />\r\n'
       b'\t<param skyYOffset="0.00000" />\r\n\t<param sunColour="1.000 0.671 0.098" />\r\n'
       b'\t<param serviceAreaSkySunAngleOffset="-33.00000" />\r\n\t<param surfaceMoisture="0.80000" />\r\n'
       b'\t<param surfaceWaterAmount="0.35000" />\r\n</sky_lighting>\r\n')


class SunsetDryTransformTest(unittest.TestCase):
    def test_dries_and_rewrites_in_the_mods_format(self):
        import build_lighting
        got = build_lighting.sunset_dry(WET, b"-120.00000")
        self.assertEqual(got, b"<?xml version='1.0' encoding='utf-8'?>\n<sky_lighting>\n"
                              b'  <param skyRotationAngle="-120.00000" />\n'
                              b'  <param skyYOffset="540.00000" />\n'
                              b'  <param sunColour="1.000 0.671 0.098" />\n'
                              b'  <param serviceAreaSkySunAngleOffset="0.00000" />\n'
                              b'  <param surfaceMoisture="0.00000" />\n'
                              b'  <param surfaceWaterAmount="0.00000" />\n'
                              b"</sky_lighting>")

    def test_missing_parameter_stops(self):
        import build_lighting
        with self.assertRaises(AssertionError):
            build_lighting.sunset_dry(WET.replace(b"skyYOffset", b"skyXOffset"), b"0.00000")


@unittest.skipUnless(NE and NE.is_file() and PIKES.is_file() and all(
    (ACCEPTED / f"lighting_{n}_00.xml").is_file() for n in NAMES), "New England, the Pikes archive or the accepted lighting absent")
class AcceptedLightingTest(unittest.TestCase):
    def test_all_three_equal_the_accepted_files_without_dirtfish(self):
        import build_lighting
        opened = []
        real = build_lighting.Arch

        class Spy(real):
            def __init__(self, path):
                opened.append(pathlib.Path(path).name)
                super().__init__(path)

        pikes = Spy(PIKES)
        try:
            with mock.patch.object(build_lighting, "Arch", Spy):
                got = build_lighting.lighting(pikes)
        finally:
            pikes.fh.close()
        self.assertEqual(sorted(got), sorted(NAMES))
        for n in NAMES:
            with self.subTest(name=n):
                self.assertEqual(got[n], (ACCEPTED / f"lighting_{n}_00.xml").read_bytes())
        self.assertNotIn("usa__twin_peaks.nefs", opened)
        self.assertIn("usa__usa_rally_01.nefs", opened)

    def test_source_mentions_no_dirtfish_archive(self):
        text = (SRC_DIR / "build_lighting.py").read_text(encoding="utf-8")
        self.assertIsNone(re.search(r'["\']usa__twin_peaks', text))


if __name__ == "__main__":
    unittest.main()
