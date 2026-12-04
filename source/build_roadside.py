"""Places DR2 stock roadside objects where DR1 Pikes Peak has its own (guard rails, rocks, signs, hay bales, cones,
fences). Nothing is converted from DR1: each DR1 object kind is replaced by a DR2 template of the same role, at the
DR1 position, orientation, id, visibility tag and guard-rail chain link.

  python build_roadside.py PIKES_ARCHIVE      -> work/roadside/... (files for build_pikes_variant.py) + report.json

DR2 sources: Spain (spain_rally_01: W-beam guard rail core_barr_armco_e_*, same 3.97 m segment as DR1's 3.98 m;
small boulders spn_rock_*) and New England (the location the Pikes files were made from: signs, cones, wire fence,
high fence, taped hay bales). Templates go into each stage slot's route_objecttypes.pssg, models into the Pikes
objects.pssg / route_objects.pssg, textures into objectstextures.pssg and patchup_ot.pssg (objmerge.py).
Instances are appended to each slot's objects.ens (which already holds the tree collision entities).
Rocks: DR1 world size (DR1 model size x instance scale) kept, so the Spanish boulder is scaled to it.
Poles with tape (cloth strung between poles) are not done yet.
"""
import collections, gzip, json, pathlib, re, struct, sys, zlib
import numpy as np
HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import nefs_read, ptree, objmerge, dr1_rocks   # noqa: E402

import paths   # noqa: E402
POC = paths.ROOT
GAME = paths.DR2
DR1 = paths.DR1 / "tracks/locations/usa/pikes_peak"
OUT = POC / "work" / "roadside"
PK = "tracks/locations/usa/pikes_peak/"
SLOTS = {0: 0, 1: 0, 2: 2, 3: 4, 4: 6, 5: 2}
SOURCES = {"ne": ("usa__usa_rally_01.nefs", "tracks/locations/usa/usa_rally_01/", "same"),
           "es": ("spain__spain_rally_01.nefs", "tracks/locations/spain/spain_rally_01/", "foreign"),
           "ca": ("canada__trois_rivieres.nefs", "tracks/locations/canada/trois_rivieres/", "foreign"),
           "ar": ("south_america__argentina_rally_01.nefs", "tracks/locations/south_america/argentina_rally_01/", "foreign"),
           "pl": ("poland__poland_rally_01.nefs", "tracks/locations/poland/poland_rally_01/", "foreign"),
           "hl": ("norway__hell_rallycross.nefs", "tracks/locations/norway/hell_rallycross/", "foreign"),
           "au": ("australia__australia_rally_01.nefs", "tracks/locations/australia/australia_rally_01/", "foreign"),
           "fr": ("france__france_rally_01.nefs", "tracks/locations/france/france_rally_01/", "foreign"),
           "d1": (None, "", "foreign")}     # DR1 Pikes Peak itself (only for objects the user asked to bring over)
ROCKS = ["spn_rock_a", "spn_rock_b", "spn_rock_c", "spn_rock_d", "spn_rock_e"]
POLE_CLOTH = "polemesh.xml305331412"   # Argentina's orange netting cloth pool (route_objecttypes.pssg)
ARMCO_LINK = {"core_barr_armco_e_main": "core_barr_armco_e_main_dam_link1_rigidbody",
              "core_barr_armco_e_main_half": "core_barr_armco_e_main_half_post_link1_rigidbody"}


# Event dressing: DR1 kind (regex) -> DR2 stock analogue of the same role and size. Options: yaw (degrees, the DR2
# model lies along another axis), fit (uniform scale so the DR2 model's x width equals the DR1 object's).
# Event objects keep DR1's own element type: DR1 static ones (with an ornament) become static + ornament, DR1
# dynamic ones dynamic, DR1 ornament-only ones ornament-only.
EVENT = [
    (r"core_suv(_low)?", "es", "core_suv", {}),
    (r"core_suv2(_low)?", "es", "core_suv2", {}),
    (r"core_van(_low)?", "pl", "core_veh_van_white_01_a", {}),
    (r"core_camper", "ar", "core_camper", {}),
    (r"core_camper_low_01", "pl", "core_camper_low_01", {}),
    (r"core_estate", "es", "core_estate", {}),
    (r"core_crowd_pickup", "ne", "core_crowd_pickup", {}),
    (r"core_crowd_pickup_b", "es", "core_veh_car_pickup_02_a", {}),
    (r"core_mpv_car(_low)?", "es", "core_mpv_car", {}),
    (r"core_padd_rv_b", "ne", "core_padd_rv_b", {}),
    (r"core_padd_rv_c", "ne", "core_veh_truck_rv_01_a", {}),
    (r"core_motorhome_low_01", "pl", "core_motorhome_low_01", {}),
    (r"core_motorhome_low_02", "pl", "core_motorhome_low_02", {}),
    (r"core_sport_car_low", "pl", "core_veh_car_sport_01_a", {}),
    (r"core_event_police_a", "ne", "core_event_police_a", {}),
    (r"core_event_emer_c", "ne", "core_veh_ambulance_02_a", {"yaw": 90}),
    (r"core_event_cherrypicker_a", "hl", "core_veh_cherrypicker_01_a", {}),
    (r"core_crowd_fast_food_d_low", "pl", "core_veh_trailer_food_01_a", {}),
    (r"core_event_gazebo", "ar", "core_event_gazebo", {}),
    (r"core_crowd_umbrella_[bc]", "es", "core_crowd_umbrella_b", {}),
    (r"core_crowd_umbrella_d", "es", "core_crowd_umbrella_d", {}),
    (r"core_event_parasol_up_a(!\d+)?", "ca", "core_event_parasol_up_a", {}),
    (r"core_event_portaloo_b~\d+", "pl", "core_crowd_portaloo_01_a", {}),
    (r"core_event_furniture_a(!\d+)?", "es", "spn_bench_a", {}),
    (r"core_event_furniture_b", "ar", "core_crowd_folding_chair_01", {}),
    (r"core_barr_blockconcrete_a~\d+", "es", "core_barr_blockconcrete_d", {}),
    (r"core_brand_scaffolding_i~[02]", "ca", "core_brand_scaffolding_h~c", {}),
    (r"core_brand_scaffolding_i~[13]", "ca", "core_brand_scaffolding_h~d", {}),
    (r"core_brand_blade_a~0", "ar", "core_brand_blade_a~a", {}),
    (r"core_brand_blade_a~1", "ar", "core_brand_blade_a~b", {}),
    (r"core_nation_flag_[ab]~\d+", "ne", "core_nation_flag_c~b", {}),
    (r"core_game_lazerstart_b_left(!\d+)?", "ne", "core_game_lazerstart_b_left", {}),
    (r"core_game_lazerstart_b_right(!\d+)?", "ne", "core_game_lazerstart_b_right", {}),
    (r"core_game_lazerfinish_b_left", "ne", "core_game_lazerfinish_b_left", {}),
    (r"core_game_lazerfinish_b_right", "ne", "core_game_lazerfinish_b_right", {}),
    (r"core_game_rcsign_k_var_01", "es", "core_game_rcsign_k_var_01", {}),
    (r"core_game_rcsign_l_var_01", "pl", "core_game_rcsign_l_var_01", {}),
    (r"pke_startline_a", "hl", "hel_start_gantry", {}),
    (r"pke_startline_board_a~\d+", "ar", "core_brand_scaffolding_cloth_b~a", {"fit": 1}),
    (r"pke_fence_wire_drape_[ab]~\d+", "ar", "core_brand_scaffolding_cloth_b~b", {"fit": 1}),
    (r"pke_(info_[ab]|picnic_sign_a|rest_sign)(!\d+)?", "ne", "sign_road_b", {}),
    # start-area chain-link fence: DR1 2.85 x 2.46 m galvanised panels every 2.7 m and their end posts (New England's
    # wire fences are 1.4 m country fences). France's chain-link panel (2.0 x 2.0 m, same left-end origin) widened
    # to DR1's panel; Trois-Rivieres' metal fence pole at DR1's post height
    (r"pke_fence_wire_main_a", "fr", "fra_fence_wire_a", {"fit": 1}),
    (r"pke_fence_wire_end_a", "ca", "core_metal_fence_b_pole", {"fit": "y"}),
    # buildings and landmarks (DR1 look in brackets)
    (r"pke_glen_cove_inn(!\d+)?", "ne", "homestead_old_b", {}),            # log lodge on stone, 24.8 x 24.7 m
    (r"pke_glen_cove_toll(!\d+)?", "ne", "cabin_small_b", {"yaw": 90}),    # small log booth
    (r"pke_glen_cove_tower(!\d+)?", "ne", "cabin_wood_a", {}),             # plank shack "Pikes Peak Mining Co"
    (r"pke_toilet_a(!\d+)?", "ne", "cabin_small_b", {"yaw": 90}),          # toilet block
    (r"pke_metal_gate_a", "ne", "gate_large_b", {}),                       # orange-red metal gate
    (r"pke_centre(!\d+)?", "au", "aus_house_brick_b", {"yaw": 90}),        # summit house, red-brown on stone, 50 m
    (r"pke_summit_hut_a(!\d+)?", "au", "aus_metalbarn_a", {}),             # grey metal industrial hut
    (r"pke_summit_hut_b(!\d+)?", "au", "aus_metalbarn_b", {"yaw": 90}),    # beige/grey army prefab
    (r"pke_summit_ruin(!\d+)?", "es", "spn_concrete_shed", {}),            # concrete walls
    (r"cal_helicopter_01_a", "ar", "cal_helicopter_01_a", {"model": True}),  # TV helicopter in the sky (same asset)
]


def event_target(kind):
    """DR1 event kind -> (source, DR2 template, options) or None."""
    for rx, s, tmpl, opt in EVENT:
        if re.fullmatch(rx, kind):
            return s, tmpl, opt
    return None


def target(kind):
    """DR1 kind -> (source, DR2 template) or None (not roadside / not done yet)."""
    ev = event_target(kind)
    if ev:
        return ev[0], ev[1]
    if kind == "pke_armco_a":
        return "es", "core_barr_armco_e_main"
    if re.fullmatch(r"pke_armco_[cefg]", kind):
        return "es", "core_barr_armco_e_main_half"
    if re.fullmatch(r"pke_[sml]_rock_[a-h]|pke_rock_rand_\w+", kind):
        return "es", "ROCK"
    if kind == "pke_haybale_a":
        # DR1's own branded "PIKES PEAK HILL CLIMB" bale, converted (user's choice over the DR2 rallycross block)
        return "d1", "pke_haybale_a"
    if kind == "pole_mesh":
        # DR1's orange safety netting = cloth spans between pole_mesh posts; DR2 Argentina has the same pair
        return "ar", "pole_mesh"
    if kind in ("core_barr_cone_a", "core_barr_cone_large_a"):
        return "ne", "core_barr_cone_a"
    if kind == "pke_fence_wire_main_a":
        return "ne", "core_barr_fence_wire_mid_hlf_b"
    if kind == "core_barr_fence_high_c":
        return "ne", "core_barr_fence_high_c"
    if kind == "pke_rd_sign_i":
        return "ne", "pke_rd_sign_i"
    if re.fullmatch(r"pke_rd_sign_\w", kind):
        return "ne", "sign_road_a" if kind[-1] in "aceg" else "sign_road_b"
    if re.fullmatch(r"pke_sp_sign_\w", kind):
        return "ne", "sign_limit_a"
    if re.fullmatch(r"pke_(br|an)_sign_\w|pke_sign_road_e", kind):
        return "ne", "sign_road_b"
    return None


class DR1Dir:
    """DR1 Pikes Peak loose files, read like an archive (gzip-compressed PSSG files are unpacked)."""
    def read(self, p):
        b = (DR1 / p).read_bytes()
        return gzip.decompress(b) if b[:2] == b"\x1f\x8b" else b

    def has(self, p):
        return (DR1 / p).exists()


class Arch:
    def __init__(self, path):
        self.a = nefs_read.Archive(pathlib.Path(path)); self.fh = self.a.path.open("rb")
        self.items = {i["path"]: i for i in self.a.items()}

    def read(self, p):
        return self.a.read(self.items[p], self.fh)

    def has(self, p):
        return p in self.items


def dr1_instances(route):
    """DR1 objects.ens entity instances: (element, id, kind, attrs, 4x4 rows, links)."""
    text = (DR1 / f"route_{route}" / "objects.ens").read_text(encoding="utf-8")
    out = []
    for m in re.finditer(r'<(TEMPLATE(?:BASIC)?ENTITYINSTANCE) ([^>]*)>(.*?)</\1>', text, re.S):
        attrs = dict(re.findall(r'(\w+)="([^"]*)"', m.group(2)))
        u = attrs.get("uri", "")
        if not u.startswith("#"):
            continue
        rows = np.array([float(x) for x in re.search(r"<TEMPLATETRANSFORM>([^<]+)<", m.group(3)).group(1).split()]).reshape(4, 4)
        links = re.findall(r'<TEMPLATEENTITYLINK index="(\d+)" primaryentity="#([^"]+)"', m.group(3))
        out.append((m.group(1), attrs["id"], u[1:], attrs, rows, links))
    return out


def dr1_cloth(route):
    """DR1 objects.ens cloth spans: [(id, [(attached entity id, attach point name)])]."""
    text = (DR1 / f"route_{route}" / "objects.ens").read_text(encoding="utf-8")
    out = []
    for m in re.finditer(r'<TEMPLATECLOTHINSTANCE id="([^"]+)" uri="#polemesh[^"]*"[^>]*>(.*?)</TEMPLATECLOTHINSTANCE>', text, re.S):
        out.append((m.group(1), re.findall(r'<TEMPLATECLOTHATTACHINSTANCE instance="#([^"]+)" name="([^"]+)"', m.group(2))))
    return out


def model_sizes(root, names=None):
    """Mean bounding-box extent of each ROOTNODE prototype ('<name> Root')."""
    out = {}
    for rn in root.of("ROOTNODE"):
        nm = (rn.s("id") or "").replace(" Root", "")
        if names and nm not in names:
            continue
        lo, hi = np.full(3, 1e9), np.full(3, -1e9)
        for k in rn.walk():
            if k.t == "BOUNDINGBOX" and k.data is not None and len(k.data) == 24:
                v = np.array(struct.unpack(">6f", bytes(k.data)))
                if np.all(v[3:] >= v[:3]) and np.any(v[3:] > v[:3]):
                    lo, hi = np.minimum(lo, v[:3]), np.maximum(hi, v[3:])
        if hi[0] > -1e8:
            out[nm] = float(np.mean(hi - lo))
    return out


def model_extents(root, names=None):
    """Bounding-box extent (x, y, z) of each ROOTNODE prototype ('<name> Root')."""
    out = {}
    for rn in ([root] if root.t == "ROOTNODE" else root.of("ROOTNODE")):
        nm = (rn.s("id") or "").replace(" Root", "")
        if names and nm not in names:
            continue
        lo, hi = np.full(3, 1e9), np.full(3, -1e9)

        def boxes(n):                       # DR2 '_ao' render nodes are ground shadow planes 2.5 m wider: skipped
            if (n.s("id") or "").startswith("_ao"):
                return
            for k in n.kids or []:
                if k.t == "BOUNDINGBOX":
                    if k.data is not None and len(k.data) == 24:
                        yield np.array(struct.unpack(">6f", bytes(k.data)))
                else:
                    yield from boxes(k)
        for v in boxes(rn):
            if np.all(v[3:] >= v[:3]) and np.any(v[3:] > v[:3]):
                lo, hi = np.minimum(lo, v[:3]), np.maximum(hi, v[3:])
        if hi[0] > -1e8:
            out[nm] = (hi - lo).tolist()
    return out


CLUSTER_SRC = "ar"                                          # Argentina's granite boulders (also in Spain, New England)
CLUSTER_BIG = [f"rock_{i:02d}" for i in range(1, 17)]      # for DR1 boulders of 3 m and more; smaller: Spain's stones


def build_clusters(d, kinds, rep):
    """DR1's backdrop rock clusters are baked meshes of many boulders, one ornament each. Each becomes a DR2 model
    '<DR1 name> Root' made of DR2 boulder LOD nodes (shared geometry, own transform: stock ornament models do the
    same with offset LOD nodes; sub-node bounding boxes stay in the node's own space), one per DR1 boulder, at its
    centre and size with a random turn. The ornament then keeps DR1's slot, matrix and track.vis index.
    Returns {name: (bounds min, bounds max)} for the pool entries."""
    proto = {}
    for nm in CLUSTER_BIG + ROCKS:
        rn = d.entry[f"{nm} Root"]
        lod = next(k for k in rn.kids if k.t == "LODVISIBLERENDERNODE")
        T0 = np.frombuffer(bytes(next(k for k in lod.kids if k.t == "TRANSFORM").data), ">f4").reshape(4, 4).astype(float)
        bb = np.frombuffer(bytes(next(k for k in lod.kids if k.t == "BOUNDINGBOX").data), ">f4").astype(float)
        proto[nm] = (rn, lod, T0, bb[:3], bb[3:])
    lib = d.library(d.lib_type[id(proto[CLUSTER_BIG[0]][0])])
    out, stats = {}, {}
    for ci, kind in enumerate(kinds):
        P = dr1_rocks.pieces(kind)
        rn0 = proto[CLUSTER_BIG[0]][0]
        root = objmerge.N("ROOTNODE", [(k, v) for k, v in rn0.attrs], [objmerge.clone(k) for k in rn0.kids
                                                                         if k.t in ("TRANSFORM", "BOUNDINGBOX")], rn0.data)
        root.set("id", objmerge.rs(f"{kind} Root"))
        lo_all, hi_all = np.full(3, 1e9), np.full(3, -1e9)
        for k, (cx, cy, cz, sx, sy, sz) in enumerate(P):
            h = (int(abs(cx) * 10) * 73856093 ^ int(abs(cz) * 10) * 19349663 ^ k * 83492791) & 0xFFFFFFFF
            pool = CLUSTER_BIG if max(sx, sz) >= 3.0 else ROCKS
            nm = pool[h % len(pool)]
            _, lod, T0, lo, hi = proto[nm]
            ext = np.maximum(hi - lo, 1e-3)
            s = float(np.clip((sx * sy * sz / np.prod(ext)) ** (1 / 3), 0.02, 3.0))
            a = (h >> 8) % 6283 / 1000.0
            R = np.array([[np.cos(a), 0, -np.sin(a)], [0, 1, 0], [np.sin(a), 0, np.cos(a)]]) * s
            c0 = (lo + hi) / 2 @ T0[:3, :3] + T0[3, :3]             # the boulder's centre in its root's space
            M = np.eye(4)
            M[:3, :3] = T0[:3, :3] @ R
            M[3, :3] = T0[3, :3] @ R + (np.array([cx, cy, cz]) - c0 @ R)
            c = objmerge.clone(lod)
            ren = {}
            for n in c.walk():
                i = n.s("id")
                if i is not None:
                    ren[i] = f"{i}~c{ci}_{k}"
                    n.set("id", objmerge.rs(ren[i]))
            for n in c.walk():
                for j, (an, av) in enumerate(n.attrs):
                    sv = objmerge.sval(av)
                    if sv and sv.startswith("#") and sv[1:] in ren:
                        n.attrs[j] = (an, objmerge.rs("#" + ren[sv[1:]]))
            tnode = next(x for x in c.kids if x.t == "TRANSFORM")
            tnode.data = M.astype(">f4").tobytes()
            root.kids.append(c)
            corners = np.array([[x, y, z] for x in (lo[0], hi[0]) for y in (lo[1], hi[1]) for z in (lo[2], hi[2])])
            w = corners @ M[:3, :3] + M[3, :3]
            lo_all, hi_all = np.minimum(lo_all, w.min(0)), np.maximum(hi_all, w.max(0))
        lib.kids.append(root)
        out[kind] = (lo_all.tolist(), hi_all.tolist())
        stats[kind] = len(P)
    d.reindex()
    rep["rock_clusters"] = dict(boulders=stats, total=sum(stats.values()))
    return out


def remove_empty_roots(d, rep, f):
    """Removes ROOTNODE prototypes left with only TRANSFORM/BOUNDINGBOX (emptied by convert.py)."""
    n = 0
    for lib in d.root.kids:
        if lib.t == "LIBRARY" and lib.kids:
            before = len(lib.kids)
            lib.kids = [e for e in lib.kids if not (e.t == "ROOTNODE" and
                                                    all(k.t in ("TRANSFORM", "BOUNDINGBOX") for k in e.kids or []))]
            n += before - len(lib.kids)
    if n:
        key = f"empty_roots_removed:{f}"
        rep["models"][key] = rep["models"].get(key, 0) + n
    d.reindex()


def drop_templates(text, names):
    """Removes the named templates (TEMPLATEENTITYREFERENCE / TEMPLATECLOTHTYPEPOOL ids) from route_objecttypes XML
    text, with every top-level element only they reach. Returns (text, number of elements removed)."""
    db = objmerge.ET.fromstring(text).find("PSSGDATABASE")
    top = {el.get("id"): el for el in db}

    def reach(roots):
        seen, todo = set(), list(roots)
        while todo:
            i = todo.pop()
            if i in seen or i not in top:
                continue
            seen.add(i)
            for n, k, f, rid in objmerge._attr_refs(top[i]):
                if f in (None, "route_objecttypes.pssg") and rid in top:
                    todo.append(rid)
        return seen
    roots = [n for n in names if n in top]
    if not roots:
        return text, 0
    keep = reach([i for i, el in top.items()
                  if el.tag in ("TEMPLATEENTITYREFERENCE", "TEMPLATECLOTHTYPEPOOL") and i not in roots])
    gone = reach(roots) - keep
    for i in gone:
        tag = top[i].tag
        m = re.compile(r'[ \t]*<' + tag + r' id="' + re.escape(i) + r'"(?:[^>]*?/>|[^>]*>.*?\n\t\t</' + tag + r'>)[ \t]*\r?\n',
                       re.S).search(text)
        assert m, i
        text = text[:m.start()] + text[m.end():]
    ids = re.findall(r'\bid="([^"]+)"', text)
    assert not any(i in gone for i in ids if i in top), "drop_templates left an element behind"
    return text, len(gone)


def stock_element_types(texts):
    t = {}
    for txt in texts:
        for m in re.finditer(r'<(TEMPLATE(?:BASIC)?ENTITYINSTANCE) [^>]*uri="route_objecttypes.pssg#([^"]+)"', txt):
            t.setdefault(m.group(2), m.group(1))
    return t


HIDDEN = "spn_rock_a"            # placeholder ornament (0.01 scale, 90 m under ground) keeping a DR1 index


def dr1_ornaments(route):
    """DR1 route ornaments.bin: (bbox6, location ornament id total, [(type name, ornament id, rot9, pos3, w17, tag)]).
    Header u32 0, 28, 1, 80, 1, 104, 1; @0x1c bbox min/max (6 floats); @0x34 ntypes, id total, 0, types offset,
    ntypes, instances offset, ninstances. Type: name offset, index, bbox 6f, 0, 0, count, -1 (48 bytes).
    Instance (120 bytes): type, ornament id, 3x3 rotation rows, position, ..., w17 flag, w20 instance tag."""
    b = (DR1 / f"route_{route}" / "ornaments.bin").read_bytes()
    bbox = struct.unpack_from("<6f", b, 0x1c)
    nt, total, _, toff, nt2, ioff, ni = struct.unpack_from("<7I", b, 0x34)
    assert nt == nt2
    names = [b[o:b.index(b"\0", o)].decode() for o in (struct.unpack_from("<I", b, toff + 48 * k)[0] for k in range(nt))]
    out = []
    for k in range(ni):
        w = struct.unpack_from("<30I", b, ioff + 120 * k); f = struct.unpack_from("<30f", b, ioff + 120 * k)
        out.append((names[w[0]], w[1], f[2:11], f[11:14], w[17], w[20]))
    return bbox, total, out


def ornaments_bin(bbox, total, recs, ref_id):
    """DR2 ornaments.bin (layout of stock New England route_0): u32 0, then three sections (offset, 0, 1);
    @40 bbox min xyz 1, max xyz 1; @72 ornament id total, 0, records offset (140), 0, count; @92 and @124 empty
    tail tables (pointing at the end); @140 records of 53 u32: w0 reference_id, w1 ornament id, w4..15 rotation rows
    and position, w17 flag, w20 instance tag, w29 1."""
    n = len(recs)
    end = 140 + 212 * n
    h = struct.pack("<10I", 0, 40, 0, 1, 92, 0, 1, 124, 0, 1)
    h += struct.pack("<8f", bbox[0], bbox[1], bbox[2], 1.0, bbox[3], bbox[4], bbox[5], 1.0)
    h += struct.pack("<5I", total, 0, 140, 0, n)
    h += struct.pack("<8I", 0, 0, end, 0, 0, end, 0, 0)
    h += struct.pack("<4I", 0, end, 0, 0)
    assert len(h) == 140
    body = bytearray(212 * n)
    for k, (tmpl, uid, M, w17, tag) in enumerate(recs):
        o = 212 * k
        struct.pack_into("<2I", body, o, ref_id[tmpl], uid)
        struct.pack_into("<12f", body, o + 16, *M[0, :3], *M[1, :3], *M[2, :3], *M[3, :3])
        struct.pack_into("<I", body, o + 68, w17)
        struct.pack_into("<I", body, o + 80, tag)
        struct.pack_into("<I", body, o + 116, 1)
    return h + bytes(body)


def fmt(rows):
    return " ".join(format(float(a), ".9g") for a in rows.reshape(-1)) + " "


def main():
    pik = Arch(sys.argv[1])
    src = {k: (Arch(GAME / "locations" / v[0]) if v[0] else DR1Dir()) for k, v in SOURCES.items()}
    rep = dict(slots={}, templates={}, models={}, textures={})
    # ---- DR1 instances and the DR2 templates they need
    inst = {r: dr1_instances(r) for r in set(SLOTS.values())}
    need = collections.defaultdict(set)
    for r, lst in inst.items():
        for el, i, kind, attrs, rows, links in lst:
            t = target(kind)
            if t:
                need[t[0]].update(ROCKS if t[1] == "ROCK" else [t[1]])
                if t[1] == "pole_mesh":
                    need[t[0]].add(POLE_CLOTH)
    model_only = collections.defaultdict(set)       # DR2 ornaments with no template (the helicopter): model only
    for r in set(SLOTS.values()):                   # ornament-only DR1 objects (event boards, distant cars, ...)
        for kind, *_ in dr1_ornaments(r)[2]:
            t = target(kind)
            if t and event_target(kind):
                (model_only if event_target(kind)[2].get("model") else need)[t[0]].add(t[1])
            if dr1_rocks.CLUSTER.fullmatch(kind):     # backdrop rock clusters: built from DR2 boulders (below)
                model_only[CLUSTER_SRC].update(CLUSTER_BIG)
                need["es"].update(ROCKS)
    assert not any(event_target(i[2]) and event_target(i[2])[2].get("model") for lst in inst.values() for i in lst), \
        "a model-only DR2 object cannot stand in for a DR1 entity"
    # ---- template closures from each source (first stock route file that has all of a template)
    closures, model_refs = {}, collections.defaultdict(set)
    for s, names in need.items():
        base = SOURCES[s][1]
        for name in sorted(names):
            for r in range(6):
                p = f"{base}route_{r}/route_objecttypes.pssg"
                if not src[s].has(p):
                    continue
                text = src[s].read(p).decode("utf-8")
                if f'<TEMPLATEENTITYREFERENCE id="{name}"' in text or f'<TEMPLATECLOTHTYPEPOOL id="{name}"' in text:
                    els, models = objmerge.template_closure(text, [name])
                    closures[(s, name)] = (els, f"route_{r}")
                    model_refs[(s, f"route_{r}")] |= models
                    break
                if s == "d1" and f'<TEMPLATEENTITY id="{name}.max"' in text:
                    # DR1 keeps the entity reference in objects.ens; DR2 wants it next to the template
                    els, models = objmerge.template_closure(text, [name + ".max"])
                    ref = objmerge.ET.Element("TEMPLATEENTITYREFERENCE", {"id": name, "uri": f"#{name}.max", "allocAlt": "5"})
                    closures[(s, name)] = ([ref] + els, f"route_{r}")
                    model_refs[(s, f"route_{r}")] |= models
                    break
            else:
                raise KeyError(f"{s}: template {name} not found")
    rep["templates"] = {f"{s}:{n}": v[1] for (s, n), v in closures.items()}
    # ---- models: location objects.pssg and route route_objects.pssg (one file shared by every Pikes slot)
    model_rename, textures = collections.defaultdict(dict), collections.defaultdict(set)   # per source
    dst = {"objects.pssg": objmerge.Pssg(pik.read(PK + "objects.pssg")),
           "route_objects.pssg": objmerge.Pssg(pik.read(PK + "route_0/route_objects.pssg"))}
    # An ornament is drawn by the model named '<ornament name> Root' (DR2's template-less helicopter shows it), so a
    # copied model must keep its root name. convert.py's emptied New England shells hold many of those names: they
    # are removed before copying (see below for why they must go anyway), so nothing is renamed '~source'.
    for f, d in dst.items():
        remove_empty_roots(d, rep, f)
    for (s, rt), name in [((s, "route_0"), n) for s, ns in model_only.items() for n in ns]:
        model_refs[(s, rt)].add(("objects.pssg", f"{name} Root"))
    for s in SOURCES:
        base, mode = SOURCES[s][1], SOURCES[s][2]
        for f in ("objects.pssg", "route_objects.pssg"):
            refs = {(rt, rid) for (ss, rt), ms in model_refs.items() if ss == s for ff, rid in ms if ff == f}
            ids = sorted({rid for _, rid in refs})
            if not ids:
                continue
            routes = sorted({rt for rt, _ in refs})
            # route models have per-file ids ('default!1'): all of a source's route models must come from one route
            assert f == "objects.pssg" or len(routes) == 1, (s, f, routes)
            route = routes[0]
            sp = objmerge.Pssg(src[s].read(base + (f if f == "objects.pssg" else f"{route}/{f}")))
            ren, tex, n = objmerge.merge_models(dst[f], sp, ids, mode, s)
            model_rename[s].update({(f, k): v for k, v in ren.items()})
            if any(k.endswith(" Root") for k in ren):
                rep.setdefault("roots_renamed", []).extend(f"{s}:{k}" for k in ren if k.endswith(" Root"))
            textures[s] |= tex
            rep["models"][f"{s}:{f}"] = dict(prototypes=len(ids), entries_copied=n, renamed=len(ren))
    # ---- textures (New England's are already in the Pikes files)
    for f in ("objectstextures.pssg", "patchup_ot.pssg"):
        d = objmerge.Pssg(pik.read(PK + f)); n_needed = n_added = 0
        for s in SOURCES:
            if SOURCES[s][2] != "foreign" or not textures[s]:
                continue
            sp = objmerge.Pssg(src[s].read(SOURCES[s][1] + f))
            n_added += len(objmerge.merge_textures(d, sp, textures[s], dr1=(s == "d1"))); n_needed += len(textures[s])
            del sp
        rep["textures"][f] = dict(needed=n_needed, added=n_added)
        (OUT / f).parent.mkdir(parents=True, exist_ok=True)
        (OUT / f).write_bytes(d.serialize())
        del d
    OUT.mkdir(parents=True, exist_ok=True)
    # convert.py emptied every New England prototype (ROOTNODE left with only TRANSFORM/BOUNDINGBOX). When a dynamic
    # entity is created the game walks every root of the model database (exe+0x140be9a20): first child, else next
    # sibling, else parent. A childless root makes it step to the next root and climb to a null parent: the crash
    # at exe+0xbe9b60. The emptied shells hold no model any more, so they are removed.
    for f, d in dst.items():
        remove_empty_roots(d, rep, f)
    cluster_kinds = sorted({k for r in set(SLOTS.values()) for k, *_ in dr1_ornaments(r)[2] if dr1_rocks.CLUSTER.fullmatch(k)})
    cluster_bounds = build_clusters(dst["objects.pssg"], cluster_kinds, rep)
    for f, d in dst.items():
        (OUT / f).write_bytes(d.serialize())
    # ---- rock sizes: DR1 model (location + routes) and Spanish boulders
    dr1_sizes = {}
    dr1_sizes.update(model_sizes(ptree.parse(gzip.decompress((DR1 / "objects.pssg").read_bytes()))[0]))
    for r in set(SLOTS.values()):
        b = (DR1 / f"route_{r}" / "route_objects.pssg").read_bytes()
        dr1_sizes.update(model_sizes(ptree.parse(gzip.decompress(b) if b[:2] == b"\x1f\x8b" else b)[0]))
    es_sizes = model_sizes(dst["objects.pssg"].root)
    rock_render = {}
    for n in ROCKS:
        els = closures[("es", n)][0]
        u = [e.get("uri") for el in els for e in el.iter() if e.tag == "TEMPLATERENDERABLE"][0]
        rid = model_rename["es"].get(("objects.pssg", u.split("#")[1]), u.split("#")[1])
        root = next(rn for rn in dst["objects.pssg"].root.of("ROOTNODE") if any(k.s("id") == rid for k in rn.walk()))
        rock_render[n] = es_sizes[root.s("id").replace(" Root", "")]
    rep["rock_model_size_m"] = {**{k: round(v, 2) for k, v in rock_render.items()}}
    dr1_ext = {}
    dr1_ext.update(model_extents(ptree.parse(gzip.decompress((DR1 / "objects.pssg").read_bytes()))[0]))
    for r in set(SLOTS.values()):
        b = (DR1 / f"route_{r}" / "route_objects.pssg").read_bytes()
        dr1_ext.update(model_extents(ptree.parse(gzip.decompress(b) if b[:2] == b"\x1f\x8b" else b)[0]))
    dr2_ext = {}
    for (s, name), (els, _) in closures.items():
        for el in els:
            for e in el.iter():
                if e.tag == "TEMPLATERENDERABLE" and e.get("uri") and "#" in e.get("uri"):
                    f_, rid = e.get("uri").split("#")
                    rid = model_rename[s].get((f_, rid), rid)
                    if f_ in dst and name not in dr2_ext:
                        root = next((rn for rn in dst[f_].root.of("ROOTNODE") if any(k.s("id") == rid for k in rn.walk())), None)
                        if root is not None:
                            dr2_ext[name] = model_extents(root, [root.s("id").replace(" Root", "")]).get(root.s("id").replace(" Root", ""))

    def dr1_extent(kind):
        base = re.split(r"[~!]", kind)[0]
        return dr1_ext.get(kind) or dr1_ext.get(base)
    rep["event_fit"] = {}
    dr1_bounds = {}                                       # converted DR1 objects: bounds for their pool entries
    for (s, name) in closures:
        if s == "d1":
            rn = next(r for r in dst["objects.pssg"].root.of("ROOTNODE") if r.s("id") == f"{name} Root")
            lod = next(k for k in rn.kids if k.t == "LODVISIBLERENDERNODE")
            v = struct.unpack(">6f", bytes(next(k for k in lod.kids if k.t == "BOUNDINGBOX").data))
            dr1_bounds[name] = (v[:3], v[3:])
    rep["dr1_objects"] = {k: [list(map(lambda x: round(x, 3), a)) for a in v] for k, v in dr1_bounds.items()}
    dr1_bounds.update(cluster_bounds)                     # new pool entries for the rock clusters
    # ---- element types used by stock files
    etypes = stock_element_types([src["ne"].read(SOURCES["ne"][1] + "route_0/objects.ens").decode("utf-8"),
                                  src["es"].read(SOURCES["es"][1] + "route_0/objects.ens").decode("utf-8")])
    # Static objects are drawn as ornaments and culled through track.vis (DR1's), which only knows DR1's own
    # ornaments. DR1 placed hay bales and high fences as dynamic entities, outside its ornament list, so as static
    # DR2 objects they were never drawn. Placed dynamic instead (stock usa_rally_02 does so for haybale_tape),
    # they draw themselves like the signs and cones.
    etypes.update({"haybale_tape": "TEMPLATEENTITYINSTANCE", "core_barr_fence_high_c": "TEMPLATEENTITYINSTANCE",
                   "core_barr_rx_barriers_a~c": "TEMPLATEENTITYINSTANCE", "pke_haybale_a": "TEMPLATEENTITYINSTANCE"})
    # ---- per slot: templates + instances
    pool_need, orn_slots, rep_orn = collections.Counter(), {}, {}
    for slot, r in SLOTS.items():
        text = pik.read(PK + f"route_{slot}/route_objecttypes.pssg").decode("utf-8")
        added = 0; tpl_rename = {}
        # the Pikes stage files still hold New England's own copies of some templates (core_camper, core_event_gazebo,
        # core_event_police_a, ...) whose models convert.py emptied, and in stages 1-5 pointing at that stage's
        # route_objects.pssg (Pikes has one, from route_0). Ornaments name their template, so a copy must keep the
        # plain name: the stale copy and whatever only it uses are removed first.
        text, n_dropped = drop_templates(text, sorted({n for (_, n) in closures}))
        rep.setdefault("stale_templates_dropped", {})[f"route_{slot}"] = n_dropped
        for (s, name), (els, _) in sorted(closures.items()):
            # templates always merge as foreign: generated ids ("initial!41") differ between stage files, also New England's
            text, n, ren = objmerge.merge_templates(text, els, "foreign", s, model_rename[s])
            added += n; tpl_rename.update(ren)
            assert name not in ren, f"template {name} renamed in route_{slot}"
        ens = pik.read(PK + f"route_{slot}/objects.ens").decode("utf-8")
        tags_used = set(re.findall(r'instance_tag="(\d+)"', ens))
        chosen, el_of = {}, {}
        only = set(filter(None, __import__("os").environ.get("ROADSIDE_ONLY", "").split(",")))    # test splits
        skip = set(filter(None, __import__("os").environ.get("ROADSIDE_SKIP", "").split(",")))
        group = lambda t: "armco" if "armco" in t[1] else "rocks" if t[1] == "ROCK" else "ne"
        for el, i, kind, attrs, rows, links in inst[r]:
            t = target(kind)
            g = "event" if t and event_target(kind) else group(t) if t else None
            if t and (not only or g in only) and g not in skip:
                chosen[i] = (t, kind, attrs, rows, links); el_of[i] = el
        lines, counts, counts_dyn, scaled = [], collections.Counter(), collections.Counter(), []
        nl, tb = "\r\n", "\t"
        # every dynamic entity needs its own instanceID (stock files: one per entity, never repeated). DR1 objects
        # that were static in DR1 (e.g. the wire fence) have none: they get fresh numbers above DR1's highest.
        dr1_ids = [int(a_["instanceID"]) for _, _, a_, _, _ in chosen.values() if "instanceID" in a_]
        next_id = max([int(x) for x in re.findall(r'instanceID="(\d+)"', ens)] + dr1_ids + [0]) + 1
        used_ids = set(int(x) for x in re.findall(r'instanceID="(\d+)"', ens))
        def place(tmpl, kind, tag, rows):
            """DR2 template and transform for a DR1 object (rocks: a Spanish boulder chosen by tag, scaled to the DR1
            rock's world size). Shared by the entity and its ornament so both always agree."""
            M = rows.copy()
            if tmpl == "ROCK":
                h = int(tag) * 2654435761 & 0xFFFFFFFF
                tmpl = ROCKS[h % len(ROCKS)]
                sc = np.linalg.norm(M[:3, :3], axis=1).mean()
                world = dr1_sizes.get(kind, 1.5) * sc
                f = min(max(world / rock_render[tmpl], 0.3), 6.0) / sc
                M[:3, :3] *= f; scaled.append(world)
            ev = event_target(kind)
            if ev:
                opt = ev[2]
                if opt.get("yaw"):
                    a_ = np.radians(opt["yaw"])
                    Ry = np.array([[np.cos(a_), 0, -np.sin(a_)], [0, 1, 0], [np.sin(a_), 0, np.cos(a_)]])
                    M[:3, :3] = Ry @ M[:3, :3]
                if opt.get("fit"):                    # uniform scale matching DR1's width (fit 1) or height ("y")
                    ax = 1 if opt["fit"] == "y" else 0
                    d1, d2 = dr1_extent(kind), dr2_ext.get(tmpl)
                    if d1 is not None and d2 is not None and d2[ax] > 1e-3:
                        M[:3, :3] *= d1[ax] / d2[ax]
            return tmpl, M
        placed = {}                                                     # tag -> (DR2 template, matrix, entity type)
        for i, ((s, tmpl), kind, attrs, rows, links) in chosen.items():
            tmpl, M = place(tmpl, kind, attrs.get("instance_tag", "0"), rows)
            name = tpl_rename.get(tmpl, tmpl)
            etype = etypes.get(tmpl, "TEMPLATEENTITYINSTANCE")
            if event_target(kind):
                etype = el_of[i]                                       # DR1's own choice: static+ornament or dynamic
            want = __import__("os").environ.get("ROADSIDE_ETYPE", "")                # test splits
            if want and (want == "basic") != (etype == "TEMPLATEBASICENTITYINSTANCE"):
                continue
            dyn_ok = __import__("os").environ.get("ROADSIDE_DYN")                   # test splits: allowed dynamic types
            if dyn_ok is not None and etype == "TEMPLATEENTITYINSTANCE" and tmpl not in dyn_ok.split(","):
                continue
            tag = attrs.get("instance_tag", "0")
            placed[int(tag)] = (tmpl, M, etype)
            a = f'id="{i}"'
            if etype == "TEMPLATEENTITYINSTANCE":
                iid = int(attrs["instanceID"]) if "instanceID" in attrs else None
                if iid is None or iid in used_ids:
                    iid = next_id; next_id += 1
                used_ids.add(iid)
                a += f' instanceID="{iid}"'
            a += f' uri="route_objecttypes.pssg#{name}" instance_tag="{tag}" layer_mask="0"'
            lines.append(2 * tb + f"<{etype} {a}>" + nl + 3 * tb + "<TEMPLATETRANSFORM>" + fmt(M) + "</TEMPLATETRANSFORM>" + nl)
            if tmpl in ARMCO_LINK and etype == "TEMPLATEENTITYINSTANCE":
                for idx, prim in links:
                    if prim in chosen and chosen[prim][0][1] in ARMCO_LINK:
                        lines.append(3 * tb + f'<TEMPLATEENTITYLINK index="{idx}" primaryentity="#{prim}">' + nl + 4 * tb +
                                     f'<TEMPLATECONSTRAINTLINK body="route_objecttypes.pssg#{ARMCO_LINK[chosen[prim][0][1]]}" />' + nl
                                     + 3 * tb + "</TEMPLATEENTITYLINK>" + nl)
            lines.append(2 * tb + f"</{etype}>" + nl)
            counts[tmpl] += 1
            if etype == "TEMPLATEENTITYINSTANCE":
                counts_dyn[tmpl] += 1
        # cloth spans (DR1 netting between two poles) -> DR2 cloth instances on Argentina's netting pool
        cloth_n = 0
        for cid, attach in dr1_cloth(r):
            ids_ = [a_ for a_, _ in attach]
            if attach and all(a_ in chosen and chosen[a_][0][1] == "pole_mesh" for a_ in ids_):
                lines.append(2 * tb + f'<TEMPLATECLOTHINSTANCE id="{cid}" uri="route_objecttypes.pssg#{tpl_rename.get(POLE_CLOTH, POLE_CLOTH)}" '
                             'startsActive="0" collisionDetection="1">' + nl)
                for a_, nm in attach:
                    lines.append(3 * tb + f'<TEMPLATECLOTHATTACHINSTANCE instance="#{a_}" name="{nm}" />' + nl)
                lines.append(2 * tb + "</TEMPLATECLOTHINSTANCE>" + nl)
                cloth_n += 1
        rep.setdefault("cloth_spans", {})[f"route_{slot}"] = cloth_n
        clash = sum(1 for _, _, a_, _, _ in chosen.values() if a_.get("instance_tag") in tags_used)
        end = ens.rindex("</PSSGDATABASE>")
        ens = ens[:end].rstrip("\t ") + "".join(lines) + "\t" + ens[end:]
        d = OUT / f"route_{slot}"; d.mkdir(parents=True, exist_ok=True)
        (d / "route_objecttypes.pssg").write_text(text, encoding="utf-8", newline="")
        (d / "objects.ens").write_text(ens, encoding="utf-8", newline="")
        # ---- ornaments (the visuals of static objects; DR1 order, ids and tags kept: track.vis indexes them)
        bbox, uid_total, orecs = dr1_ornaments(r)
        recs, ocount, hidden = [], collections.Counter(), collections.Counter()
        orn_tags = set()
        for kind, uid, rot, pos, w17, tag in orecs:
            orn_tags.add(tag)
            rows = np.eye(4); rows[:3, :3] = np.array(rot).reshape(3, 3); rows[3, :3] = pos
            got = placed.get(tag)
            t = target(kind)
            if got and got[2] == "TEMPLATEBASICENTITYINSTANCE":
                tmpl, M = got[0], got[1]                                  # static object: this is its visual
            elif kind in cluster_bounds:
                tmpl, M = kind, rows                                      # DR2 boulders at DR1's spots, DR1's slot
            elif t and got is None:
                tmpl, M = place(t[1], kind, tag, rows)
                if etypes.get(tmpl) != "TEMPLATEBASICENTITYINSTANCE" and tmpl not in ROCKS and not event_target(kind):
                    tmpl, M = None, None
            else:
                tmpl, M = None, None                                      # dynamic object draws itself / no DR2 analogue
            if tmpl is None:                                              # hidden placeholder keeps the index
                tmpl = HIDDEN; M = np.diag([0.01, 0.01, 0.01, 1.0]); M[3, :3] = (pos[0], -90.0, pos[2]); hidden[kind] += 1
            recs.append((tmpl, uid, M, w17, tag)); ocount[tmpl] += 1
        extra = 0
        for tag, (tmpl, M, et) in placed.items():                       # static DR2 objects DR1 drew as entities
            if et == "TEMPLATEBASICENTITYINSTANCE" and tag not in orn_tags:
                recs.append((tmpl, uid_total + extra, M, 0, tag)); extra += 1; ocount[tmpl] += 1
        for tmpl in set(ocount) | set(counts):
            pool_need[tmpl] = max(pool_need[tmpl], ocount.get(tmpl, 0) + counts_dyn.get(tmpl, 0), counts.get(tmpl, 0))
        orn_slots[slot] = (bbox, uid_total + extra, recs)
        rep["slots"].setdefault(f"route_{slot}", {})
        rep_orn[f"route_{slot}"] = dict(dr1_records=len(orecs), appended=extra, by_type=dict(ocount),
                                        hidden_by_dr1_type=dict(hidden.most_common()))
        rep["slots"][f"route_{slot}"] = dict(dr1_route=r, templates_added=added, objects=dict(counts), dynamic=dict(counts_dyn),
                                             instance_tag_clashes_with_trees=clash,
                                             rock_world_size_m=np.percentile(scaled, [10, 50, 90]).round(2).tolist() if scaled else None)
    # ---- ornament reference ids, pools and LOD attributes, then the ornaments.bin files
    refs_text = pik.read(PK + "ornaments_references.xml").decode("utf-8-sig")
    src_refs = {s: src[s].read(SOURCES[s][1] + "ornaments_references.xml").decode("utf-8-sig")
                for s in SOURCES if src[s].has(SOURCES[s][1] + "ornaments_references.xml")}
    line_re = lambda n: re.compile(r'[ \t]*<instanceref reference_id="(\d+)" filename="' + re.escape(n) + r'"[^>]*/>\r?\n?')
    ref_id, added_refs = {}, []
    for tmpl, need in sorted(pool_need.items()):
        m = line_re(tmpl).search(refs_text)
        if not m:
            for s in src_refs:
                m2 = line_re(tmpl).search(src_refs[s])
                if m2:
                    line = m2.group(0).rstrip("\r\n")
                    end = refs_text.rindex("</instancelist>")
                    refs_text = refs_text[:end].rstrip(" \t") + "    " + line.strip() + "\r\n  " + refs_text[end:]
                    added_refs.append(tmpl); m = line_re(tmpl).search(refs_text); break
            else:
                # a converted DR1 object: new pool entry, id from its name, bounds from the model
                rid = zlib.crc32(tmpl.encode()) & 0x7FFFFFFF
                assert f'reference_id="{rid}"' not in refs_text
                lo, hi = dr1_bounds[tmpl]
                line = (f'<instanceref reference_id="{rid}" filename="{tmpl}" prebaked_shadows="0" '
                        f'bounds_min="{lo[0]:.6f} {lo[1]:.6f} {lo[2]:.6f} " bounds_max="{hi[0]:.6f} {hi[1]:.6f} {hi[2]:.6f} " '
                        f'max_instances="{need}" />')
                end = refs_text.rindex("</instancelist>")
                refs_text = refs_text[:end].rstrip(" \t") + "    " + line + "\r\n  " + refs_text[end:]
                added_refs.append(tmpl); m = line_re(tmpl).search(refs_text)
        ref_id[tmpl] = int(m.group(1))
        cur = int(re.search(r'max_instances="(\d+)"', m.group(0)).group(1))
        want = max(cur, int(need * 1.25) + 8)
        if want != cur:
            new = re.sub(r'max_instances="\d+"', f'max_instances="{want}"', m.group(0))
            refs_text = refs_text[:m.start()] + new + refs_text[m.end():]
    n_refs = len(re.findall(r"<instanceref ", refs_text))
    refs_text = re.sub(r'reference_num="\d+"', f'reference_num="{n_refs}"', refs_text, count=1)
    refs_text = objmerge.sort_references(refs_text)            # stock order: ascending reference_id
    (OUT / "ornaments_references.xml").write_text("﻿" + refs_text, encoding="utf-8", newline="")
    attr_src = {s: src[s].read(SOURCES[s][1] + "route_0/ornament_attributes.xml").decode("utf-8") for s in SOURCES
                if src[s].has(SOURCES[s][1] + "route_0/ornament_attributes.xml")}
    # draw distances: a DR2 stand-in is drawn at least as far as DR1 drew the objects it replaces (Spain's small
    # roadside stones stop at 100 m, DR1's rocks at 500-850 m; the stand-ins are scaled up to DR1's size)
    LODRX = r'name="([^"]+)" lod_distance_00="([\d.]+)" lod_distance_01="([\d.]+)" lod_distance_02="([\d.]+)"'
    dr1_lod = {}
    for r in set(SLOTS.values()):
        a1 = (DR1 / f"route_{r}" / "ornament_attributes.xml").read_text(encoding="utf-8", errors="replace")
        d1 = {m.group(1): tuple(float(m.group(k)) for k in (2, 3, 4)) for m in re.finditer(LODRX, a1)}
        for kind in {k for k, *_ in dr1_ornaments(r)[2]} | {i[2] for i in inst[r]}:
            t = ("cl", kind) if kind in cluster_bounds else target(kind)
            v = t and (d1.get(kind) or d1.get(re.split(r"[~!]", kind)[0]))
            if not v:
                continue
            for tm in (ROCKS if t[1] == "ROCK" else [t[1]]):
                dr1_lod[tm] = tuple(max(a_, b_) for a_, b_ in zip(dr1_lod.get(tm, (0, 0, 0)), v))
    rep["lod_from_dr1"] = {k: v for k, v in sorted(dr1_lod.items())}

    def raise_lod(m):
        v = dr1_lod.get(m.group(1))
        if not v:
            return m.group(0)
        x = [max(float(m.group(k)), v[k - 2]) for k in (2, 3, 4)]
        return f'name="{m.group(1)}" lod_distance_00="{x[0]:.2f}" lod_distance_01="{x[1]:.2f}" lod_distance_02="{x[2]:.2f}"'
    for slot, (bbox, uid_total, recs) in orn_slots.items():
        at = pik.read(PK + f"route_{slot}/ornament_attributes.xml").decode("utf-8")
        for tmpl in sorted(set(r_[0] for r_ in recs) | set(pool_need)):
            if f'name="{tmpl}"' in at:
                continue
            line = next((m.group(0).strip() for s in attr_src for m in
                         [re.search(r'<ornament_attributes name="' + re.escape(tmpl) + r'"[^>]*/>', attr_src[s])] if m), None)
            line = line or (f'<ornament_attributes name="{tmpl}" lod_distance_00="60.00" lod_distance_01="250.00" '
                            'lod_distance_02="500.00" key_feature="1" envmap_only_feature="0" shadowmap_only_feature="0" '
                            'max_single_instances="-1" />')
            end = at.rindex("</ornament_attribute_list>")
            at = at[:end].rstrip(" \t\r\n") + "\n\t" + line + "\n" + at[end:]
        at = re.sub(LODRX, raise_lod, at)
        (OUT / f"route_{slot}" / "ornament_attributes.xml").write_text(at, encoding="utf-8", newline="")
        (OUT / f"route_{slot}" / "ornaments.bin").write_bytes(ornaments_bin(bbox, uid_total, recs, ref_id))
        rep_orn[f"route_{slot}"]["records"] = len(recs)
    rep["ornaments"] = rep_orn
    rep["ornament_refs_added"] = added_refs
    rep["pools"] = {k: int(v) for k, v in pool_need.items()}
    for rx, s, tmpl, opt in EVENT:
        d1 = next((v for k, v in dr1_ext.items() if re.fullmatch(rx, k)), None)
        rep["event_fit"][rx] = dict(dr2=tmpl, dr1_size=d1 and [round(x, 2) for x in d1],
                                    dr2_size=dr2_ext.get(tmpl) and [round(x, 2) for x in dr2_ext[tmpl]], **opt)
    (OUT / "report.json").write_text(json.dumps(rep, indent=2))
    print(json.dumps(rep, indent=1))


if __name__ == "__main__":
    main()
