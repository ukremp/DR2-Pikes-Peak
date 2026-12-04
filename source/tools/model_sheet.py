r"""Contact sheet of the textures a model uses, to choose DR2 analogues by eye (and to compare with DR1).

  python model_sheet.py SOURCE MODEL [MODEL ...]
    SOURCE: dr1 (DR1 Pikes Peak), pikes (installed Pikes archive), or a stock location (e.g. usa__usa_rally_01)
    MODEL:  model name without " Root" (e.g. core_suv, douglas_fir_01_a, pke_glen_cove_inn)
  -> work\diag\sheet_<source>.png (normal, specular and AO maps are skipped)

Looks for '<MODEL> Root' in objects.pssg, trees.pssg and route_N/route_objects.pssg, and for textures in the matching
texture files (objectstextures/patchup_ot, treestextures, route_objectstextures/route_patchup_ot).
"""
import gzip, pathlib, re, sys
HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE.parent))
from build_roadside import Arch, GAME, POC, DR1, PK   # noqa: E402
import objmerge, texsheet   # noqa: E402

MODEL_FILES = ["objects.pssg", "trees.pssg"] + [f"route_{r}/route_objects.pssg" for r in range(7)]
TEX_FILES = ["patchup_ot.pssg", "objectstextures.pssg", "treestextures.pssg"] + \
    [f"route_{r}/{f}" for r in range(7) for f in ("route_patchup_ot.pssg", "route_objectstextures.pssg")]


def reader(src):
    if src == "dr1":
        def rd(rel):
            p = DR1 / rel
            if not p.exists():
                return None
            b = p.read_bytes()
            return gzip.decompress(b) if b[:2] == b"\x1f\x8b" else b
        return rd
    a = Arch(POC / "pikes" / "usa__pikes_peak.nefs" if src == "pikes" else GAME / "locations" / (src + ".nefs"))
    base = PK if src == "pikes" else next(x for x in a.items if x.endswith("/objects.pssg")).rsplit("/", 1)[0] + "/"
    return lambda rel: a.read(base + rel) if a.has(base + rel) else None


def textures_of(d, root):
    todo, seen, out = [d.entry[root]], set(), []
    while todo:
        e = todo.pop()
        if id(e) in seen:
            continue
        seen.add(id(e))
        for n in e.walk():
            for k, v in n.attrs:
                s = objmerge.sval(v)
                if s and "#" in s and s.split("#")[0].endswith("textures.pssg"):
                    out.append(s.split("#", 1)[1])
                elif s and s.startswith("#") and s[1:] in d.entry:
                    todo.append(d.entry[s[1:]])
    return list(dict.fromkeys(out))


def main():
    src, names = sys.argv[1], sys.argv[2:]
    rd = reader(src)
    models = {}
    for rel in MODEL_FILES:
        b = rd(rel)
        if b:
            d = objmerge.Pssg(b)
            for n in names:
                if n not in models and f"{n} Root" in d.entry:
                    models[n] = textures_of(d, f"{n} Root")
    wanted = {t for ts in models.values() for t in ts if not re.search(r"_(n|s|nm|ao|g|lm)(\.|_)|_LM", t, re.I)}
    tex = {}
    for rel in TEX_FILES:
        if not wanted - set(tex):
            break
        b = rd(rel)
        if b:
            for t in objmerge.Pssg(b).root.of("TEXTURE"):
                i = t.s("id")
                if i in wanted and (i not in tex or (t.u("width") or 0) > (tex[i].u("width") or 0)):
                    tex[i] = t
    items = []
    for n in names:
        if n not in models:
            items.append((f"{n}: not found", None)); continue
        for t in [x for x in models[n] if x in wanted]:
            try:
                items.append((f"{n}: {t}", texsheet.pssg_texture_image(tex[t]) if t in tex else None))
            except Exception as e:
                items.append((f"{n}: {t} ({type(e).__name__})", None))
    out = POC / "work" / "diag" / f"sheet_{src}.png"
    out.parent.mkdir(parents=True, exist_ok=True)
    print(texsheet.sheet(items, out, cell=230, cols=5))


if __name__ == "__main__":
    main()
