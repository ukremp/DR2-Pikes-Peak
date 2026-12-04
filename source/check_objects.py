"""Checks the files build_roadside.py wrote (work/roadside) for broken references before they go into an archive.

  python check_objects.py          -> prints problems per file, exit code 1 if any

Checks: duplicate ids in each route_objecttypes.pssg; every local '#id' and model 'objects.pssg#id' /
'route_objects.pssg#id' reference resolves; every objects.ens uri names a template or cloth pool; instanceIDs are
unique; every ornaments.bin reference_id is in ornaments_references.xml and its template exists in that route;
every texture a copied model uses is in objectstextures.pssg and patchup_ot.pssg; no childless ROOTNODE.
"""
import collections, pathlib, re, struct, sys
HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import objmerge   # noqa: E402

import paths   # noqa: E402
OUT = paths.ROOT / "work" / "roadside"
problems = collections.defaultdict(list)


def main():
    models = {f: objmerge.Pssg((OUT / f).read_bytes()) for f in ("objects.pssg", "route_objects.pssg")}
    roots = {e.s("id") for d in models.values() for e in d.root.of("ROOTNODE")}
    for f, d in models.items():
        for e in d.root.of("ROOTNODE"):
            if all(k.t in ("TRANSFORM", "BOUNDINGBOX") for k in e.kids or []):
                problems[f].append(f"childless ROOTNODE {e.s('id')}")
    tex = {f: {n.s("id") for n in objmerge.Pssg((OUT / f).read_bytes()).root.of("TEXTURE")}
           for f in ("objectstextures.pssg", "patchup_ot.pssg")}
    used_tex = set()
    for f, d in models.items():
        for e in d.root.walk():
            for k, v in e.attrs:
                s = objmerge.sval(v)
                if s and s.startswith("objectstextures.pssg#"):
                    used_tex.add(s.split("#", 1)[1])
                elif s and s.startswith("#") and s[1:] not in d.entry:
                    problems[f].append(f"{e.t}.{k} -> {s} missing")
    for f, names in tex.items():
        miss = sorted(used_tex - names)
        if miss:
            problems[f].append(f"{len(miss)} textures missing, e.g. {miss[:5]}")
    refs = (OUT / "ornaments_references.xml").read_text(encoding="utf-8-sig")
    ref_name = {int(a): b for a, b in re.findall(r'<instanceref reference_id="(\d+)" filename="([^"]+)"', refs)}
    for slot in range(6):
        d = OUT / f"route_{slot}"
        text = (d / "route_objecttypes.pssg").read_text(encoding="utf-8")
        ids = re.findall(r'\bid="([^"]+)"', text)
        dup = [i for i, n in collections.Counter(ids).items() if n > 1]
        if dup:
            problems[f"route_{slot}/route_objecttypes"].append(f"{len(dup)} duplicate ids, e.g. {dup[:5]}")
        templates = set(re.findall(r'<TEMPLATE(?:ENTITYREFERENCE|CLOTHTYPEPOOL) id="([^"]+)"', text))
        ens = (d / "objects.ens").read_text(encoding="utf-8")
        # only what is used: templates named by objects.ens or by an ornament, and everything they reach (stock New
        # England templates nothing places keep references to models convert.py emptied; they are never loaded)
        db = objmerge.ET.fromstring(text).find("PSSGDATABASE")
        top = {el.get("id"): el for el in db}
        all_ids = set(ids)
        bo = (d / "ornaments.bin").read_bytes()
        used = set(re.findall(r'uri="route_objecttypes\.pssg#([^"]+)"', ens))
        used |= {ref_name.get(struct.unpack_from("<I", bo, 140 + 212 * k)[0])
                 for k in range(struct.unpack_from("<I", bo, 88)[0])}
        todo, seen = [u for u in used if u in top], set()
        while todo:
            i = todo.pop()
            if i in seen:
                continue
            seen.add(i)
            for n, k, f, rid in objmerge._attr_refs(top[i]):
                v = (f or "") + "#" + rid
                if f in (None, "route_objecttypes.pssg"):
                    if rid in top:
                        todo.append(rid)
                    elif rid not in all_ids:                         # nested ids (sub-entities) are fine
                        problems[f"route_{slot}/route_objecttypes"].append(f"{i}: {k} -> {v} missing")
                elif f in models and rid not in models[f].entry:
                    problems[f"route_{slot}/route_objecttypes"].append(f"{i}: {k} -> {v} missing")
        for u in set(re.findall(r'uri="route_objecttypes\.pssg#([^"]+)"', ens)):
            if u not in templates:
                problems[f"route_{slot}/objects.ens"].append(f"uri {u} not a template")
        pool = {b_: int(c_) for b_, c_ in re.findall(r'filename="([^"]+)"[^>]*max_instances="(\d+)"', refs)}
        dyn = collections.Counter(re.findall(r'<TEMPLATEENTITYINSTANCE [^>]*uri="route_objecttypes\.pssg#([^"]+)"', ens))
        for u, c in dyn.items():
            if u in templates and "polemesh" not in u and pool.get(u, 0) < c:
                problems[f"route_{slot}/pools"].append(f"{u}: {c} dynamic, pool {pool.get(u)}")
        iids = re.findall(r'instanceID="(\d+)"', ens)
        dup = [i for i, n in collections.Counter(iids).items() if n > 1]
        if dup:
            problems[f"route_{slot}/objects.ens"].append(f"{len(dup)} duplicate instanceIDs")
        ent_ids = re.findall(r'<TEMPLATE\w*INSTANCE id="([^"]+)"', ens)
        dup = [i for i, n in collections.Counter(ent_ids).items() if n > 1]
        if dup:
            problems[f"route_{slot}/objects.ens"].append(f"{len(dup)} duplicate entity ids, e.g. {dup[:3]}")
        b = (d / "ornaments.bin").read_bytes()
        n = struct.unpack_from("<I", b, 88)[0]
        for k in range(n):
            rid = struct.unpack_from("<I", b, 140 + 212 * k)[0]
            if rid not in ref_name:
                problems[f"route_{slot}/ornaments.bin"].append(f"record {k}: reference_id {rid} not in references")
            elif ref_name[rid] + " Root" not in roots:            # an ornament is drawn by its '<name> Root' model
                problems[f"route_{slot}/ornaments.bin"].append(f"{ref_name[rid]}: no '{ref_name[rid]} Root' model")
        print(f"route_{slot}: {len(templates)} templates, {len(ent_ids)} entities ({len(iids)} dynamic), {n} ornaments")
    for f, p in problems.items():
        uniq = list(dict.fromkeys(p))
        print(f"PROBLEM {f}: {len(p)}  " + "; ".join(uniq[:6]))
    print("OK" if not problems else "FAILED")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    main()
