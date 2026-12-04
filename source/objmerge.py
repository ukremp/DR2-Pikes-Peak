"""Copies DR2 entity templates, with the models and textures they use, from a stock DR2 location into the Pikes files.

Nothing is converted: stock DR2 data is copied with everything it references.

  route_objecttypes.pssg (XML)   TEMPLATEENTITYREFERENCE / TEMPLATEENTITY and every top-level element they reach
                                 through '#id' references (shapes, renderables, behaviours, ...). Renderables point
                                 at models: 'objects.pssg#id' (location) or 'route_objects.pssg#id' (route).
  objects.pssg / route_objects   binary PSSG; a model is a ROOTNODE prototype in LIBRARY NODE that references
                                 shader instances, segment sets, data blocks ('#id', often generated '!xyz' ids).
  objectstextures.pssg           4x4 placeholder TEXTUREs ('objectstextures.pssg#name' in shader inputs);
  patchup_ot.pssg                the full-size TEXTUREs, same names.

mode 'same'    : the source is the location the Pikes files were made from (New England). Entries with an id that
                 already exists are reused; ROOTNODE prototypes that convert.py emptied get their children back.
mode 'foreign' : any other location. Shader groups are shared; every other id that already exists in the target
                 is renamed (suffix ~<tag>), and every reference inside the copied data is updated.
"""
import re
import xml.etree.ElementTree as ET
import ptree
from ptree import N, rs

REF = re.compile(r"^([\w.\-]+\.(?:pssg|xml))?#(.+)$")
MODEL_FILES = ("objects.pssg", "route_objects.pssg", "trees.pssg")


def sval(v):
    if len(v) >= 4 and int.from_bytes(v[:4], "big") == len(v) - 4:
        try:
            return v[4:].decode("utf8")
        except UnicodeDecodeError:
            return None
    return None


def clone(n):
    return N(n.t, list(n.attrs), None if n.kids is None else [clone(k) for k in n.kids], n.data)


class Pssg:
    def __init__(self, data):
        self.data = data
        self.root, self.schema = ptree.parse(data)
        self.reindex()

    def reindex(self):
        self.entry, self.lib_type = {}, {}
        for lib in self.root.kids:
            if lib.t != "LIBRARY":
                continue
            for e in lib.kids or []:
                self.lib_type[id(e)] = lib.s("type")
                for n in e.walk():
                    i = n.s("id")
                    if i is not None:
                        self.entry.setdefault(i, e)

    def library(self, typ):
        for lib in self.root.kids:
            if lib.t == "LIBRARY" and lib.s("type") == typ:
                return lib
        lib = N("LIBRARY", [("type", rs(typ))], [])
        self.root.kids.append(lib)
        return lib

    def serialize(self):
        return ptree.serialize(self.root, self.schema)


def refs_of(e):
    for n in e.walk():
        for k, v in n.attrs:
            s = sval(v)
            if s and "#" in s:
                m = REF.match(s)
                if m:
                    yield m.group(1), m.group(2)


def merge_models(dst, src, start_ids, mode, tag):
    """Copies the prototypes holding start_ids and their dependencies. Returns (renamed ids, texture names)."""
    todo = [src.entry[i] for i in start_ids]
    seen, order, textures = set(), [], set()
    while todo:
        e = todo.pop()
        if id(e) in seen:
            continue
        seen.add(id(e)); order.append(e)
        for f, rid in refs_of(e):
            if f is None and rid in src.entry:
                todo.append(src.entry[rid])
            elif f == "objectstextures.pssg":
                textures.add(rid)
    rename, copied, taken = {}, [], set(dst.entry)
    for e in order:
        eid = e.s("id")
        typ = src.lib_type[id(e)]
        if e.t == "SHADERGROUP" and eid not in dst.entry and any(
                g.s("id").lower() == eid.lower() for g in dst.root.of("SHADERGROUP")):
            continue                                                         # same shader under another case
        if eid in dst.entry and (mode == "same" or e.t == "SHADERGROUP"):
            de = dst.entry[eid]
            if mode == "same" and e.t == "ROOTNODE" and all(k.t in ("TRANSFORM", "BOUNDINGBOX") for k in de.kids or []):
                de.kids = [clone(k) for k in e.kids]                         # prototype emptied by convert.py
            continue
        c = clone(e)
        for n in c.walk():
            i = n.s("id")
            if i is not None and i in taken:
                new, k = f"{i}~{tag}", 0
                while new in taken:
                    k += 1; new = f"{i}~{tag}{k}"
                rename[i] = new; n.set("id", rs(new)); taken.add(new)
            elif i is not None:
                taken.add(i)
        dst.library(typ).kids.append(c)
        copied.append(c)
    teach_schema(dst, src)
    retarget_shaders(dst, src, copied)
    for c in copied:                                                          # local references follow renames
        for n in c.walk():
            for j, (k, v) in enumerate(n.attrs):
                s = sval(v)
                if s and s.startswith("#") and s[1:] in rename:
                    n.attrs[j] = (k, rs("#" + rename[s[1:]]))
    dst.reindex()
    return rename, textures, len(copied)


def _defs(group):
    return [k.s("name") for k in group.kids or [] if k.t == "SHADERINPUTDEFINITION"]


def retarget_shaders(dst, src, copied):
    """Copied shader instances use the target's shader group of the same name (case-insensitive; DR1 writes
    'Object_Norm.fx'). SHADERINPUT parameterID indexes the group's input list, so inputs are renumbered by input
    name; inputs the target group lacks (DR1 extras) are dropped."""
    groups = {}
    for g in dst.root.of("SHADERGROUP"):
        groups.setdefault(g.s("id"), g); groups.setdefault(g.s("id").lower(), g)
    for c in copied:
        for si in c.walk():
            if si.t != "SHADERINSTANCE" or si.kids is None:
                continue
            gname = (si.s("shaderGroup") or "#")[1:]
            sg, dg = src.entry.get(gname), groups.get(gname) or groups.get(gname.lower())
            if sg is None or dg is None:
                continue
            sdefs, ddefs = _defs(sg), _defs(dg)
            if sdefs == ddefs and dg.s("id") == gname:
                continue
            new = []
            for k in si.kids:
                if k.t != "SHADERINPUT":
                    new.append(k); continue
                name = sdefs[k.u("parameterID")]
                if name in ddefs:
                    k.set("parameterID", ptree.ru(ddefs.index(name))); new.append(k)
            new.sort(key=lambda k: k.u("parameterID", 0) if k.t == "SHADERINPUT" else -1)
            si.kids = new
            si.set("shaderGroup", rs("#" + dg.s("id")))
            si.set("parameterCount", ptree.ru(len(ddefs)))
            si.set("parameterSavedCount", ptree.ru(sum(1 for k in new if k.t == "SHADERINPUT")))


def teach_schema(dst, src):
    """Lets dst serialize node attributes it never used itself: the source schema says which class declares each
    attribute id (an attribute is often declared on a base class, e.g. RENDERINSTANCE.streamCount), and the same
    (declaring class, name) pair is looked up in dst's schema."""
    decl = {a: t for (t, an), a in src.schema.attr_id.items()}
    for (t, name), a in src.schema.observed.items():
        if (t, name) in dst.schema.observed or (t, name) in dst.schema.attr_id:
            continue
        if t not in dst.schema.type_id:
            raise KeyError(f"node type {t} is not in the target file's schema")
        d = dst.schema.attr_id.get((decl.get(a), name))
        if d is None:
            raise KeyError(f"{t}.{name} (declared on {decl.get(a)}) is not in the target file's schema")
        dst.schema.observed[(t, name)] = d


def dr1_texture(t):
    """DR2 TEXTURE attributes for a DR1 texture: arraySize (DR2 always writes it) and sRGB colour maps (as the
    terrain conversion does for *_d.tga)."""
    if t.get("arraySize") is None:
        attrs = []
        for k, v in t.attrs:
            if k == "imageBlockCount":
                attrs.append(("arraySize", ptree.ru(1)))
            attrs.append((k, v))
        t.attrs = attrs
    fmt = t.s("texelFormat")
    if t.s("id").endswith("_d.tga") and fmt in ("dxt1", "dxt5"):
        t.set("texelFormat", rs(fmt + "_srgb"))


def merge_textures(dst, src, names, dr1=False):
    """Adds the named TEXTUREs of src that dst lacks. Returns the names added."""
    have = {n.s("id") for n in dst.root.of("TEXTURE")}
    srcs = {n.s("id"): n for n in src.root.of("TEXTURE")}
    lib = dst.library("RENDERINTERFACEBOUND")
    added = []
    for name in sorted(names):
        if name in have:
            continue
        if name not in srcs:
            raise KeyError(f"texture {name} not in source")
        c = clone(srcs[name])
        if dr1:
            dr1_texture(c)
        lib.kids.append(c); added.append(name)
    teach_schema(dst, src)
    return added


def sort_references(text):
    """*_references.xml: stock lists every <instanceref> in ascending reference_id order (trees and ornaments, all
    locations). New entries appended at the end break that order; objects12's appended Scotland tree entries were
    never drawn. Returns the text with the entries re-sorted, everything else unchanged."""
    a = text.index("<instancelist")
    a = text.index(">", a) + 1
    b = text.rindex("</instancelist>")
    lines = re.findall(r"<instanceref [^>]*/>", text[a:b])
    nl = "\r\n" if "\r\n" in text[a:b] else "\n"
    indent = re.search(r"\n([ \t]*)<instanceref", text[a:b]).group(1)
    tail_indent = re.search(r"([ \t]*)$", text[:b]).group(1)
    lines.sort(key=lambda s: int(re.search(r'reference_id="(\d+)"', s).group(1)))
    ids = [int(re.search(r'reference_id="(\d+)"', s).group(1)) for s in lines]
    assert len(ids) == len(set(ids)), "duplicate reference_id"
    return text[:a] + nl + "".join(indent + s + nl for s in lines) + tail_indent + text[b:]


# ------------------------------------------------------------------------------------------------ XML templates
def _attr_refs(el):
    for n in el.iter():
        for k, v in n.attrib.items():
            m = REF.match(v)
            if m and k != "props" and k != "impulse":
                yield n, k, m.group(1), m.group(2)


def template_closure(src_text, names):
    """Top-level elements of src needed by the named templates, and the model references they make."""
    db = ET.fromstring(src_text).find("PSSGDATABASE")
    top = {el.get("id"): el for el in db}
    todo, seen, order, models = list(names), set(), [], set()
    while todo:
        i = todo.pop()
        if i in seen:
            continue
        if i not in top:
            raise KeyError(f"template element {i} not found")
        seen.add(i); order.append(top[i])
        for n, k, f, rid in _attr_refs(top[i]):
            if f in (None, "route_objecttypes.pssg"):
                if rid in top:
                    todo.append(rid)
            elif f in MODEL_FILES:
                models.add((f, rid))
    return order, models


def merge_templates(dst_text, elements, mode, tag, model_rename):
    """Appends copies of elements to dst XML text. model_rename: {(file, old id): new id}."""
    dst_ids = set(re.findall(r'\bid="([^"]+)"', dst_text))
    out, rename = [], {}
    els = []
    if mode == "foreign":
        # a top-level element already in dst with identical content is reused, as long as everything it references
        # is reused too (fixpoint); every other clashing id gets a fresh '~tag' name
        dtop = {el.get("id"): ET.tostring(el) for el in ET.fromstring(dst_text).find("PSSGDATABASE")}
        reuse = {el.get("id") for el in elements if dtop.get(el.get("id")) == ET.tostring(el)}
        ids_in = {el.get("id"): {n.get("id") for n in el.iter() if n.get("id")} for el in elements}
        local = {el.get("id"): {rid for _, _, f, rid in _attr_refs(el) if f in (None, "route_objecttypes.pssg")}
                 for el in elements}
        changed = True
        while changed:
            changed = False
            for i in list(reuse):
                if any(r not in reuse and any(r in ids_in[j] for j in ids_in if j not in reuse) for r in local[i]):
                    reuse.discard(i); changed = True
        elements = [el for el in elements if el.get("id") not in reuse]
    for el in elements:
        if mode == "same" and el.get("id") in dst_ids:
            continue
        els.append(ET.fromstring(ET.tostring(el)))
    if mode == "foreign":
        taken = set(dst_ids) | {n.get("id") for el in els for n in el.iter() if n.get("id")}
        for el in els:
            for n in el.iter():
                i = n.get("id")
                if i is not None and i in dst_ids and i not in rename:
                    new, k = f"{i}~{tag}", 0
                    while new in taken:
                        k += 1; new = f"{i}~{tag}{k}"
                    rename[i] = new; taken.add(new)
    for el in els:
        for n in el.iter():
            if n.get("id") in rename:
                n.set("id", rename[n.get("id")])
        for n, k, f, rid in list(_attr_refs(el)):
            if f in (None, "route_objecttypes.pssg") and rid in rename:
                n.set(k, (f or "") + "#" + rename[rid])
            elif f in MODEL_FILES and (f, rid) in model_rename:
                n.set(k, f + "#" + model_rename[(f, rid)])
        out.append("\t\t" + ET.tostring(el, encoding="unicode").strip() + "\r\n")
    end = dst_text.rindex("</PSSGDATABASE>")
    head = dst_text[:end].rstrip("\t ")
    return head + "".join(out) + "\t" + dst_text[end:], len(out), rename
