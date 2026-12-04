r"""Borrowed lighting for the Pikes stage conditions (design: docs/2026-11-22-pikes-stage-conditions-design.md).

A conditions preset loads lighting_<time>_<surface>_00.xml from the stage archive by its time code; Pikes (cloned from
New England) lacks three that the Time of day x Conditions selectors need. All three come from stock game files:
  lighting_sunset_dry_00.xml  New England's lighting_sunset_wet_00.xml, dried (sunset_dry below), sun as Pikes' sunset
                              (lighting_sunset_wet_00.xml)
  lighting_dusk_wet_00.xml    Scotland (rally_03), copied, sun as Pikes' dusk   (lighting_dusk_dry_00.xml)
  lighting_night_wet_00.xml   Scotland (rally_03), copied, sun as Pikes' night  (lighting_night_dry_00.xml)
The two copies keep every byte but skyRotationAngle (sun and sky direction). Output: work/lighting/. Never writes
game files.

  python build_lighting.py [--force] [PIKES_ARCHIVE]

PIKES_ARCHIVE is the Pikes stage archive whose own lighting files give the sun directions (default: the installed
ROOT/pikes/usa__pikes_peak.nefs). rebuild_pikes.py passes this run's trees stage, which already holds them and lacks
the three files added here; --force allows an archive that has them already.
"""
import pathlib, re, sys
HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
from build_roadside import Arch, GAME, POC, PK   # noqa: E402

OUT = POC / "work" / "lighting"
NAMES = ("sunset_dry", "dusk_wet", "night_wet")
# copied: output name -> (donor location archive, Pikes file whose sun direction is used)
BORROW = {
    "dusk_wet": ("uk__scotland_rally_03", "dusk_dry"),
    "night_wet": ("uk__scotland_rally_03", "night_dry"),
}
# derived: lighting_sunset_dry_00.xml. Until 2026-11-28 it was copied from a DirtFish file that the owner's Free Roam
# Location Conditions mod had added (stock DirtFish has only midday dry/wet), so a stock game lacked it. That file was
# New England's lighting_sunset_wet_00.xml rewritten by the mod; the same derivation from stock New England gives
# the accepted file byte for byte (objects21 unchanged).
SUNSET_FROM = ("usa__usa_rally_01", "sunset_wet")    # stock location, its file that is dried; sun: Pikes' same file
SKY_Y_OFFSET = b"540.00000"              # skyYOffset of DirtFish's stock lighting_midday_dry_00.xml (the mod's value)
SERVICE_AREA_SUN_OFFSET = b"0.00000"     # serviceAreaSkySunAngleOffset of the same stock DirtFish file
SUNSET_SET = {b"surfaceMoisture": b"0.00000", b"surfaceWaterAmount": b"0.00000",        # dry road
              b"skyYOffset": SKY_Y_OFFSET, b"serviceAreaSkySunAngleOffset": SERVICE_AREA_SUN_OFFSET}
ROT = re.compile(rb'(skyRotationAngle=")([^"]*)(")')
PARAM = re.compile(rb'<param\s+([A-Za-z0-9_]+)="([^"]*)"\s*/>')


def rotation(b):
    m = ROT.findall(b)
    assert len(m) == 1, "expected one skyRotationAngle"
    return m[0][1]


def sunset_dry(wet, rot):
    """lighting_sunset_dry_00.xml from a sunset_wet file: SUNSET_SET applied, skyRotationAngle = rot, written as the
    Free Roam mod wrote it (header line, <sky_lighting>, '  <param key="value" />' per named parameter, LF, no
    final newline; parameters without a name are dropped)."""
    pairs = PARAM.findall(wet)
    keys = [k for k, _ in pairs]
    assert len(set(keys)) == len(keys), "duplicate parameter"
    assert all(k in keys for k in SUNSET_SET) and b"skyRotationAngle" in keys, "sunset_wet lacks a parameter"
    lines = [b"<?xml version='1.0' encoding='utf-8'?>", b"<sky_lighting>"]
    for k, v in pairs:
        v = rot if k == b"skyRotationAngle" else SUNSET_SET.get(k, v)
        lines.append(b'  <param %s="%s" />' % (k, v))
    lines.append(b"</sky_lighting>")
    return b"\n".join(lines)


def _stock(loc, name):
    """lighting_<name>_00.xml of the stock location archive loc."""
    a = Arch(GAME / "locations" / (loc + ".nefs"))
    try:
        return a.read(next(p for p in a.items if p.endswith(f"/lighting_{name}_00.xml")))
    finally:
        a.fh.close()


def lighting(pikes):
    """{name: bytes} for NAMES; pikes = the Pikes stage archive (Arch), source of the sun directions."""
    loc, ref = SUNSET_FROM
    out = {"sunset_dry": sunset_dry(_stock(loc, ref), rotation(pikes.read(PK + f"lighting_{ref}_00.xml")))}
    for name, (loc, ref) in BORROW.items():
        donor = _stock(loc, name)
        want = rotation(pikes.read(PK + f"lighting_{ref}_00.xml"))
        out[name] = ROT.sub(lambda m: m.group(1) + want + m.group(3), donor)
        assert ROT.sub(b"", out[name]) == ROT.sub(b"", donor), "only skyRotationAngle may change"
    return out


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    force = "--force" in argv
    rest = [a for a in argv if a != "--force"]
    src = pathlib.Path(rest[0]) if rest else POC / "pikes" / "usa__pikes_peak.nefs"
    pikes = Arch(src)
    for name in NAMES:
        assert not pikes.has(PK + f"lighting_{name}_00.xml") or force, f"{name} already in {src}"
    OUT.mkdir(parents=True, exist_ok=True)
    for name, data in lighting(pikes).items():
        (OUT / f"lighting_{name}_00.xml").write_bytes(data)
        print(f"{name}: sun {rotation(data).decode()}  ({len(data)} bytes)")


if __name__ == "__main__":
    main()
