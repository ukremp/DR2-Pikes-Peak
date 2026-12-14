"""One command for the Pikes Peak location archive build chain (the stages DEVELOPMENT.md section 3 lists).

  python rebuild_pikes.py OUT_FOLDER [--from base|resets|trees] [--install]

  OUT_FOLDER   new folder under pikes\\ for the finished archive (written as pikes\\OUT_FOLDER\\usa__pikes_peak.nefs;
               an archive names itself inside, so it is never renamed afterwards)
  --from       first stage to run (default: trees). Earlier stages are read from their saved archives:
                 base    pikes\\base           base conversion (build_base.py: convert.py / pack.py, terrain, roads,
                                               DR1 trees)
                 resets  pikes\\resets         + DR1 grass, crowds, reset walls (DRES removed, REST widened)
                 trees   pikes\\trees          + tree models, far trees, forest map (build_trees, build_forestmap)
               and the last stage always runs: roadside, event, building and rock objects (build_roadside).
  --install    copy the result over pikes\\usa__pikes_peak.nefs and update hashes.json (refused while the game runs)

Stages (each writes its intermediate archive, so a later run can start from it):
  base -> grass + crowds -> pikes\\grasscrowd -> reset walls -> pikes\\resets -> trees + forest map -> pikes\\trees
       -> roadside objects (+ check_objects.py, must print OK) + borrowed lighting (build_lighting.py) -> pikes\\OUT_FOLDER
build_all.py runs the same stage functions (stage_resets, stage_trees, stage_objects) with ROOT = paths.ROOT and a
`drop` callback that deletes each intermediate archive once the next stage has read it; this CLI keeps them all.
Never writes game files. Python: the codex runtime python (numpy, PIL, cryptography).
"""
import hashlib, json, pathlib, shutil, subprocess, sys, time

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import paths   # noqa: E402

P = "tracks/locations/usa/pikes_peak"
ARCH = "usa__pikes_peak.nefs"
GRASS_TYPEMAP = "0,7,4,8,2,1,9,3"            # DR1 grass type -> Argentina grass type
WIDEN_SLOTS = "0,1,3,4"                     # Sector 1 (slots 2, 5) was widened by the older widen.py, in base
ORDER = ["base", "resets", "trees"]


def run(*args):
    """One build script through paths.run_step (cwd = ROOT); raises paths.StepFailed."""
    t0 = time.time()
    shown = [pathlib.Path(str(a)).name if ("\\" in str(a) or "/" in str(a)) and "=" not in str(a) else str(a) for a in args]
    print(">", " ".join(shown[:4]) + (f" ... ({len(args) - 4} more)" if len(args) > 4 else ""), flush=True)
    out = paths.run_step(*args)
    print(f"  ok ({time.time() - t0:.0f} s)", flush=True)
    return out


def variant(src, dst, pairs):
    """pairs: (archive path relative to the location, local file, added?)"""
    args = [HERE / "build_pikes_variant.py", src, dst]
    for rel, local, add in pairs:
        args.append(("+" if add else "") + f"{P}/{rel}={local}")
    run(*args)


def archive(root, name):
    return pathlib.Path(root) / "pikes" / name / ARCH


def _work(root):
    """ROOT/work. The steps write under paths.ROOT (their cwd and PIKES_ROOT), so root must be that folder."""
    root = pathlib.Path(root)
    if root.resolve() != pathlib.Path(paths.ROOT).resolve():
        raise ValueError(f"stage root {root} is not paths.ROOT {paths.ROOT} (set PIKES_ROOT)")
    return root / "work"


def _dropped(drop, name):
    if drop is not None:
        drop(name)


def stage_resets(root, drop=None):
    """base -> DR1 grass (Argentina grass models), Pikes heightfield, DR1 crowds -> walls. drop("base") and
    drop("grasscrowd") are called once those archives have been read for the last time."""
    work = _work(root)
    run(HERE / "build_grass_grs.py", work / "grass" / "grass_arg.grs", GRASS_TYPEMAP)
    run(HERE / "build_heightfield.py")
    run(HERE / "build_crowds.py")
    g = work / "grass_crowd" / "arg"
    pairs = [("grass.grs", work / "grass" / "grass_arg.grs", False),
             ("landscape.heightfield", work / "grass" / "landscape.heightfield", False),
             ("ground_cover.pssg", g / "ground_cover.pssg", False),
             ("ground_cover.xml", g / "ground_cover.xml", False),
             ("ground_cover_config.xml", g / "ground_cover_config.xml", False)]
    pairs += [(f"route_{n}/crowd_standing2.bin", work / "crowd" / f"route_{n}" / "crowd_standing2.bin", False) for n in range(6)]
    variant(archive(root, "base"), archive(root, "grasscrowd"), pairs)
    _dropped(drop, "base")
    run(HERE / "build_resets.py", archive(root, "grasscrowd"), "DRES")
    run(HERE / "widen_rest.py", archive(root, "grasscrowd"), WIDEN_SLOTS)
    variant(archive(root, "grasscrowd"), archive(root, "resets"),
            [(f"route_{n}/resetlines.cqtc", work / "resets" / f"route_{n}" / "resetlines.cqtc", False) for n in range(6)])
    _dropped(drop, "grasscrowd")


def stage_trees(root, drop=None):
    """resets -> tree models (New England firs, Scotland firs for aspens, Greek dead snags), DR1 far forest as
    real far trees near the road, heightfield forest map (Scotland's distant fir stands) beyond. drop("resets")
    afterwards."""
    work = _work(root)
    run(HERE / "build_trees.py", archive(root, "resets"))
    run(HERE / "build_forestmap.py", archive(root, "resets"))
    t, f = work / "trees", work / "forest"
    pairs = [(n, t / n, False) for n in ("trees.pssg", "treestextures.pssg", "trees_references.xml")]
    pairs += [(f"route_{r}/{n}", t / f"route_{r}" / n, False) for r in range(6)
              for n in ("trees.bin", "tree_attributes.xml", "objects.ens")]
    pairs += [("landscape.heightfield", f / "landscape.heightfield", False),
              ("distance_trees.pssg", f / "distance_trees.pssg", True)]
    variant(archive(root, "resets"), archive(root, "trees"), pairs)
    _dropped(drop, "resets")


def stage_objects(root, out, drop=None):
    """trees -> roadside, event, building and backdrop-rock objects, and the borrowed lighting -> the archive `out`
    (a path named usa__pikes_peak.nefs). drop("trees") afterwards."""
    work = _work(root)
    run(HERE / "build_roadside.py", archive(root, "trees"))
    chk = run(HERE / "check_objects.py")
    assert chk.strip().splitlines()[-1] == "OK", chk[-2000:]
    w = work / "roadside"
    pairs = [(n, w / n, False) for n in ("objects.pssg", "objectstextures.pssg", "patchup_ot.pssg", "ornaments_references.xml")]
    for r in range(6):
        pairs.append((f"route_{r}/route_objects.pssg", w / "route_objects.pssg", False))
        pairs += [(f"route_{r}/{n}", w / f"route_{r}" / n, False)
                  for n in ("route_objecttypes.pssg", "objects.ens", "ornaments.bin", "ornament_attributes.xml")]
    # borrowed lighting for the Time of day x Conditions selectors (build_lighting.py), added files. The sun
    # directions come from Pikes' own lighting in this run's trees stage (the finished archive does not exist yet).
    run(HERE / "build_lighting.py", "--force", archive(root, "trees"))
    pairs += [(f"lighting_{n}_00.xml", work / "lighting" / f"lighting_{n}_00.xml", True)
              for n in ("sunset_dry", "dusk_wet", "night_wet")]
    # stock DR2 road rain on the road meshes (rain.py): no water film over the road on wet runs
    run(HERE / "build_rain.py", archive(root, "trees"), work / "rain")
    pairs += [(p.relative_to(work / "rain").as_posix(), p, False) for p in sorted((work / "rain").rglob("*.pssg"))]
    variant(archive(root, "trees"), out, pairs)
    _dropped(drop, "trees")


def sha256(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 24), b""):
            h.update(chunk)
    return h.hexdigest().upper()


def game_running():
    """True while dirtrally2.exe runs. tasklist's output is compared as bytes: piped, it is in the OEM code page
    (a localized "no tasks" line, such as German "ausgef\x81hrt" in cp850, decodes neither as ANSI nor as UTF-8)."""
    try:
        r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq dirtrally2.exe", "/NH"], capture_output=True)
    except OSError:                              # no tasklist: not Windows, so not the game
        return False
    return b"dirtrally2.exe" in (r.stdout or b"").lower()


def main():
    args = sys.argv[1:]
    if not args or args[0].startswith("-"):
        raise SystemExit(__doc__)
    out = args[0]
    assert out not in ("base", "grasscrowd", "resets", "trees"), "that folder holds an intermediate stage"
    start = args[args.index("--from") + 1] if "--from" in args else "trees"
    assert start in ORDER, start
    root = paths.ROOT
    pikes = root / "pikes"
    t0 = time.time()
    try:
        if ORDER.index(start) <= ORDER.index("base"):
            stage_resets(root)
        if ORDER.index(start) <= ORDER.index("resets"):
            stage_trees(root)
        stage_objects(root, archive(root, out))
    except paths.StepFailed as e:
        print(e.tail)
        raise SystemExit(f"failed: {e.script}")
    h = sha256(archive(root, out))
    print(f"built {archive(root, out)}  sha256 {h}  ({time.time() - t0:.0f} s)")
    if "--install" in args:
        if game_running():
            raise SystemExit("the game is running: close it, then copy the archive (not installed)")
        shutil.copyfile(archive(root, out), pikes / ARCH)
        assert sha256(pikes / ARCH) == h
        hj = root / "hashes.json"
        d = json.loads(hj.read_text())
        d["pikes"] = h
        hj.write_text(json.dumps(d, indent=2) + "\n")
        print("installed as pikes\\usa__pikes_peak.nefs, hashes.json updated")


if __name__ == "__main__":
    main()
