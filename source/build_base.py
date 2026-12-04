"""Base stage: ROOT/pikes/base/usa__pikes_peak.nefs from stock game files only (DR1 Pikes Peak, DR2 New England and
the DR2 exe's own archives).

  python build_base.py [--keep-work]

Game folders and ROOT come from paths.py (PIKES_DR1 / PIKES_DR2 / PIKES_ROOT or paths.local.json). The steps (STEPS)
run in order through paths.run_step (cwd = ROOT); build_all.py runs the same list. Afterwards ROOT/work/base/ (the
1 GB of stage files and the 4.1 GB New England archive in between) is removed unless --keep-work; it is left in
place when a step fails. ROOT/cache/ (2.3 GB) stays: extract_inputs.py owns it. Measured 2026-11-28: 96 s, peak 11 GB
under ROOT. Reproduces the owner's frozen pikes/base (made 2026-11-17 over several sessions) byte for byte
(SHA-256 FE8D0BA1...FC93); tests/test_build_base.py checks it entry by entry. Never writes game files.
"""
import pathlib
import shutil
import sys
import time

SRC = pathlib.Path(__file__).resolve().parent
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))
import paths  # noqa: E402

WORK = pathlib.PurePosixPath("work/base")                   # ROOT-relative: everything between the steps
OUTPUT = pathlib.PurePosixPath("pikes/base/usa__pikes_peak.nefs")

# (name, script, args); args are ROOT-relative because every step runs with cwd = ROOT.
STEPS = [
    # 1. ROOT/cache: the converter's three PSSG inputs, extracted from the games and checked against inputs.json.
    #    DR1's terrain (tracksplit.pssg, gunzipped) is what gets converted; New England's terrain gives the DR2
    #    shader input lists, the schema and terrain_lod's vertex colour; the shader pack (exe-headed game_1.dat)
    #    is only parsed (no output depends on it). The original cache\ was hand-made and is gone; this build
    #    confirms the two tracksplit hashes of inputs.json (the converted tracksplit.pssg comes out identical).
    ("cache", SRC / "extract_inputs.py", ["cache/"]),
    # 2. convert.py -> ROOT/work/base/stage: DR1 routes 0, 2, 4, 6 as New England stage files (terrain and road
    #    meshes with DR2 shaders, collision re-encoded, reset walls v1 -> v3, progress / AI / camera files, splines,
    #    start grids), DR1 trees as New England trees (trees.bin, collision twins in objects.ens within 45 m of the
    #    road, trees_references.xml pools), New England's objects emptied (objects.pssg, route_objects.pssg,
    #    ornaments.bin, light_placement.xml: light placement was emptied in the base build), water removed.
    #    The older widen.py runs inside it: Sector 1 (DR1 route_2) REST pushed out to the tree belt. The top-level
    #    convert.py / pack.py made today's base; source/build/ holds their Nov 7 versions (no trees, no widening).
    ("convert", SRC / "convert.py", []),
    # 3. pack.py -> ROOT/work/base/output/usa__usa_rally_01.nefs: stock New England with the stage files in its six
    #    slots (slot -> DR1 route 0,0,2,4,6,2) and a routesplit.pssg entry added to each slot that has one; New
    #    England's own data follows byte for byte.
    ("pack", SRC / "pack.py", []),
    # 4. build_pikes_location.py -> ROOT/pikes/base/usa__pikes_peak.nefs: every file of step 3's archive under its
    #    own location pikes_peak (tracks/locations/usa/pikes_peak/..., co-driver files renamed, audio_dataset.xml's
    #    bank paths moved); an archive names itself inside, so it is written under its final name.
    ("location", SRC / "build_pikes_location.py", []),
]


def clean_work(root):
    """Removes ROOT/work/base (and nothing else)."""
    target = pathlib.Path(root) / WORK
    if target.exists():
        shutil.rmtree(target)


def main(argv):
    keep = "--keep-work" in argv
    unknown = [a for a in argv if a != "--keep-work"]
    if unknown:
        print("usage: build_base.py [--keep-work]")
        return 2
    root = paths.ROOT
    t0 = time.time()
    for i, (name, script, args) in enumerate(STEPS, 1):
        t = time.time()
        print("[%d/%d] %s: %s %s" % (i, len(STEPS), name, script.name, " ".join(args)), flush=True)
        try:
            paths.run_step(script, *args)
        except paths.StepFailed as e:
            print(e.tail)
            print("base stage failed at step %s; %s kept for diagnosis" % (name, root / WORK))
            return 2 if name == "cache" and e.returncode == 2 else 1     # 2: a game file is not stock
        print("  ok (%d s)" % (time.time() - t), flush=True)
    if not keep:
        clean_work(root)
    print("wrote %s (%d s)" % (root / OUTPUT, time.time() - t0))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
