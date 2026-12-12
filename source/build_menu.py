"""Builds the Pikes Peak menu files that the plugin hands to the game in place of the live ones.

Input: the live system/screens.bin, flow.bin and states.bin from the player's own game_1.dat (stock, or with other
menu mods such as the owner's Expert Graphics + Free Roam Location Conditions), extracted read-only by
extract_inputs.py into work/live_system. Output: _pikes_peak_poc/menu/*.bin and menu/replace.txt.
game_1.dat itself is never modified. The plugin swaps a file only when the buffer the game loads has the exact
size and FNV-1a 64 hash recorded in replace.txt, so any other game_1.dat (a mod update, a game patch) simply
keeps the stock menus.

Changes:
  screens.bin  Freeplay "RaceNet Clubs" tile shows PIKES PEAK / "Hillclimb | Pikes Peak, USA" (strings that
               already exist in the language file). New screen vehicle_select_pikes (copy of the Time Trial car
               screen without the leaderboard button). Only when the Free Roam Location Conditions mod's screen
               free_roam_conditions_select has its free_roam_location_index selector: also pikes_peak_select (E4-E9, unused since E10; copy of that
               screen with a Stage selector) and its state 4170000001. The plugin needs neither (it reads
               pikes_stage_index only when the screen declares it). E12: tt_stage_select_pikes (copy of the Time
               Trial stage select with Time of day + Conditions selectors in place of Location Conditions).
  states.bin   New states using those screens (same state classes as Free Roam conditions / TT car select /
               TT stage select).
  flow.bin     Main menu "clubs" link -> Pikes stage select (E12) -> Pikes car select -> setup event -> race start.
"""
import copy, json, pathlib, sys
import xml.etree.ElementTree as ET

sys.path[:0] = [str(pathlib.Path(__file__).resolve().parent)]
import paths   # noqa: E402
from ego_formats import read_xml, write_bin_xml, xml_semantics   # noqa: E402

# Stage selector order -> DR2 route slot of usa_rally_01 (pack.py ROUTE_MAP: slot 0 = DR1 route_0 full course,
# slot 2 = route_2 sector 1, slot 3 = route_4 sector 2, slot 4 = route_6 sector 3). The plugin uses the same table.
# Sidebar picture per stage (DR1 route 0/2/4/6, daytime dry); texture ids from build_frontend.py
SIDEBAR = ["pikes_peak_route_0_day_dry", "pikes_peak_route_2_day_dry", "pikes_peak_route_4_day_dry", "pikes_peak_route_6_day_dry"]
# --diag-sidebar: one new Pikes texture, then stock textures from the same bundle, another bundle and the base bundle
if "--diag-sidebar" in sys.argv:
    SIDEBAR = ["pikes_peak_route_0_day_dry", "s_twin_peaks", "tile_image_clubs", "usa_rally_01_route_0_l"]
STAGES = [("lng_pikes_peak_route_0", "route_0"), ("lng_pikes_peak_route_2", "route_2"),
          ("lng_pikes_peak_route_4", "route_3"), ("lng_pikes_peak_route_6", "route_4")]

TILE_SUBTITLE = "lng_hillclimb_tile_subtitle"   # text supplied by the plugin: CONQUER THE RACE TO THE CLOUDS
TILE_TEXTURE = "tile_image_hillclimb"
PIKES_STATE = "4170000001"      # StateScreenFreeRoamConditionsSelect -> pikes_peak_select (E4-E9 screen, now unused)
TT_STAGE_STATE = "3364148925"   # StateTimeTrialStageSelect (tt_stage_select): since E10 the PIKES PEAK tile opens it;
                                # the plugin pre-selects the Pikes Peak location when the tile is pressed
PIKES_VSTATE = "4170000002"     # StateVehicleSelectTimeTrial -> vehicle_select_pikes
PIKES_SSTATE = "4170000003"     # StateTimeTrialStageSelect -> tt_stage_select_pikes (E12): the PIKES PEAK tile opens it
PIKES_SSCREEN = "tt_stage_select_pikes"
# Time of day and Conditions selectors (texts from the plugin's language hook); index -> preset in pikes_plugin.c
TIMES_OF_DAY = ["lng_pikes_tod_dawn", "lng_pikes_tod_day", "lng_pikes_tod_dusk", "lng_pikes_tod_night"]
SURFACES = ["lng_pikes_surface_dry", "lng_pikes_surface_wet"]
ROADS = ["lng_pikes_road_tarmac", "lng_pikes_road_gravel"]
# Their values (default Day / Clear, then the last confirmed choice) are created by the plugin (hk_stage_fill).
# flow node ids must stay below 2**28: every stock id does, and E4 ids above it froze the menu
N_SCREEN, N_VEHICLE, N_STORE, N_GHOST, N_SETUP = "260100001", "260100002", "260100003", "260100004", "260100005"
MAIN_MENU = "102601274"
EVENT_DONE = "45788687"         # StateSaveOnExit, shared by Free Roam and Time Trial after StateSetupEvent


def fnv64(b):
    h = 0xcbf29ce484222325
    for x in b:
        h = ((h ^ x) * 0x100000001b3) & 0xFFFFFFFFFFFFFFFF
    return h


class MenuSourceError(Exception):
    """game_1.dat's menu files are not what the build expects (another menu mod changed them)."""

    def __init__(self, screen_id, what=None):
        self.screen_id = screen_id
        super().__init__("menu build: %s in game_1.dat (another menu mod?)" % (what or "screen %s not found" % screen_id))


def one(it, what, screen=False):
    """The single element of `it`; `screen` marks `what` as a screen id."""
    it = list(it)
    if len(it) != 1:
        raise MenuSourceError(what, None if screen else "%s: %d found, 1 expected" % (what, len(it)))
    return it[0]


def need(ok, what):
    if not ok:
        raise MenuSourceError(what, "unexpected %s" % what)


def location_conditions_screen(root):
    """The Free Roam screen of the Free Roam Location Conditions mod (stock game_1.dat has the screen without the
    free_roam_location_index selector), else None."""
    fr = next((s for s in root.iter("Screen") if s.get("id") == "free_roam_conditions_select"), None)
    if fr is not None and "free_roam_location_index" in ET.tostring(fr, encoding="unicode"):
        return fr
    return None


def add_pikes_peak_select(fr, worlds):
    """E4-E9: the Pikes conditions screen, modelled on Free Roam's (needs the Free Roam Location Conditions mod)."""
    ps = copy.deepcopy(fr)
    ps.set("id", "pikes_peak_select")
    items = ps.find("items")
    title = one((i for i in items if i.get("id") == "title"), "title item")
    one(title.iter("BTextStatic"), "title text").set("string", "lng_pikes_peak_hillclimb")
    cond = one((i for i in items if i.get("id") == "item_1"), "conditions item")
    stage = copy.deepcopy(cond)
    stage.set("id", "stage")
    stage.set("glyph", "smart_set.1.switch")
    one((t for t in stage.iter("BTextStatic") if t.get("glyph") == "text_title"), "stage label").set("string", "lng_stage")
    combo = one(stage.iter("IBComboTextStatic"), "stage combo")
    combo.set("data_path", "pikes_stage_index")
    combo.set("value_list", ";".join(k for k, _ in STAGES))
    cond.set("glyph", "smart_set.2.switch")
    items.insert(list(items).index(cond), stage)
    beh = ps.find("behaviours")
    decl = one(beh.iter("SBDataDeclarator"), "data declarator")
    ET.SubElement(decl, "data", {"data_path": "pikes_stage_index", "type": "int", "value": "0"})
    one(beh.iter("SBScreenTitle"), "screen title").set("string_id", "lng_location_pikes_peak")
    side = one((b for b in beh.iter("BTextData") if b.get("glyph") == "smart_sidebar.text_title"), "sidebar title")
    side_i = list(beh).index(side)
    beh.remove(side)
    beh.insert(side_i, ET.Element("BTextStatic", {"glyph": "smart_sidebar.text_title", "string": "lng_location_pikes_peak"}))
    # Sidebar picture follows the Stage selector. Textures come from pikes_frontend.nefs (build_frontend.py), which
    # also holds the sunset / wet / heavy rain versions for when the conditions selector drives the picture too.
    img = one((b for b in beh.iter("BTextureData") if b.get("glyph") == "smart_sidebar.location_image"), "sidebar image")
    beh.remove(img)
    item = ET.Element("Item", {"id": "sidebar_image", "glyph": "smart_sidebar"})
    choice = ET.SubElement(item, "IBTextureChoice", {"glyph": "location_image", "data_path": "pikes_stage_index",
                                                     "watch_data": "true", "default_value_id": SIDEBAR[0]})
    for i, tex in enumerate(SIDEBAR):
        ET.SubElement(choice, "value_string", {"value": str(i), "string_id": tex})
    items.insert(list(items).index(title) + 1, item)
    flow = one(beh.iter("SBScrollableItemFlow"), "item flow")
    need(flow.text.split() == ["item_1", "apply"], "Free Roam conditions item flow")
    flow.text = flow.text.replace("item_1", "stage\n                item_1", 1)
    w = worlds[fr]
    w.insert(list(w).index(fr) + 1, ps)


def build_screens(root):
    # 1. the tile
    tiles = one((s for s in root.iter("Screen") if s.get("id") == "other_modes"), "other_modes", True)
    clubs = one((i for i in tiles.iter("Item") if i.get("id") == "clubs"), "clubs tile")
    # HILLCLIMB (existing key lng_hub_se_hillclimb); the subtitle key's text comes from the plugin's language hook
    swaps = {("text_title", "lng_clubs_tile_title"): "lng_hub_se_hillclimb",
             ("text_title_disabled", "lng_clubs_tile_title"): "lng_hub_se_hillclimb",
             ("text_subtitle", "lng_clubs_tile_subtitle"): TILE_SUBTITLE}
    done = 0
    for t in clubs.iter("BTextStatic"):
        k = (t.get("glyph"), t.get("string"))
        if k in swaps:
            t.set("string", swaps[k]); done += 1
    need(done == 3, "clubs tile texts")
    tex = one((t for t in clubs.iter("BTextureStatic") if t.get("texture") == "tile_image_clubs"), "tile picture")
    tex.set("texture", TILE_TEXTURE)      # added to b_nonpersistent.pssg by build_frontend_assets.py
    need(one((x for x in clubs.iter("IBSelectableSimple")), "tile select").get("select_value") == "clubs",
         "clubs tile select")

    # 2. E4-E9 Pikes conditions screen, only where the Free Roam Location Conditions screen exists
    worlds = {s: w for w in root.iter("World") for s in w.findall("Screen")}
    fr = location_conditions_screen(root)
    if fr is not None:
        add_pikes_peak_select(fr, worlds)

    # 3. Pikes car select: Time Trial car screen without the leaderboard hot button
    tv = one((s for s in root.iter("Screen") if s.get("id") == "vehicle_select_timetrial"), "vehicle_select_timetrial", True)
    pv = copy.deepcopy(tv)
    pv.set("id", "vehicle_select_pikes")
    removed = 0
    for parent in pv.iter():
        for c in list(parent):
            if c.tag == "SBHotButtonScreenEvent" and c.get("event_primary") == "leaderboard":
                parent.remove(c); removed += 1
    need(removed == 1, "TT car screen leaderboard button")
    w = worlds[tv]
    w.insert(list(w).index(tv) + 1, pv)

    # 4. Pikes stage select (E12): the Time Trial stage select with Time of day + Conditions selectors instead of the
    # stock Location Conditions list (which can only offer the region's two presets). The plugin reads the two indices
    # at the Time Trial confirm and sets the conditions preset (pikes_plugin.c, PIKES_PRESET).
    ts = one((s for s in root.iter("Screen") if s.get("id") == "tt_stage_select"), "tt_stage_select", True)
    ss = copy.deepcopy(ts)
    ss.set("id", PIKES_SSCREEN)
    items = ss.find("items")
    cond = one((i for i in items if i.get("id") == "item_3"), "location conditions item")
    cond.remove(one(cond.iter("IBComboTextData"), "conditions combo"))
    one(cond.iter("BTextStatic"), "conditions label").set("string", "lng_pikes_time_of_day")
    at = [c.tag for c in cond].index("IBAnimated")
    cond.insert(at, ET.Element("IBComboTextStatic", {"data_path": "pikes_time_index", "value_list": ";".join(TIMES_OF_DAY),
                                                     "text_glyph": "text_value"}))
    surf = copy.deepcopy(cond)
    surf.set("id", "item_4")
    surf.set("glyph", "smart_set.4.switch")
    one(surf.iter("BTextStatic"), "surface label").set("string", "lng_pikes_surface")
    c = one(surf.iter("IBComboTextStatic"), "surface combo")
    c.set("data_path", "pikes_surface_index"); c.set("value_list", ";".join(SURFACES))
    items.insert(list(items).index(cond) + 1, surf)
    # Surface (gravel, 1.1.0): Tarmac / Gravel. The plugin (E15) reads pikes_road_index at the confirm and runs the
    # gravel route records with the gravel files of pikes_frontend.nefs (build_gravel.py).
    road = copy.deepcopy(surf)
    road.set("id", "item_5")
    road.set("glyph", "smart_set.5.switch")
    one(road.iter("BTextStatic"), "road label").set("string", "lng_pikes_road")
    c = one(road.iter("IBComboTextStatic"), "road combo")
    c.set("data_path", "pikes_road_index"); c.set("value_list", ";".join(ROADS))
    items.insert(list(items).index(surf) + 1, road)
    # No SBDataDeclarator: it applied its defaults after the screen was filled and reset the selectors (E13 first
    # try). The plugin creates both values while the stage select fills its screen, set to the last confirmed choice.
    beh = ss.find("behaviours")
    flow = one(beh.iter("SBScrollableItemFlow"), "stage select item flow")
    need(flow.text.split() == ["item_1", "item_3", "apply"], "TT stage select item flow")
    flow.text = flow.text.replace("item_3", "item_3\n          item_4\n          item_5", 1)
    w = worlds[ts]
    w.insert(list(w).index(ts) + 1, ss)
    return root


def build_states(root, has_pikes_select=True):
    ids = {e.get("id") for e in root}
    need(PIKES_STATE not in ids and PIKES_VSTATE not in ids and PIKES_SSTATE not in ids, "unused Pikes state ids")
    st = one((e for e in root if e.get("id") == TT_STAGE_STATE), "TT stage select state")
    assert st.tag == "StateTimeTrialStageSelect", st.tag
    s = ET.Element(st.tag, dict(st.attrib, id=PIKES_SSTATE, screen_name=PIKES_SSCREEN))
    root.insert(list(root).index(st) + 1, s)
    tv = one((e for e in root if e.get("id") == "1640611015"), "TT car state")
    need(tv.tag == "StateVehicleSelectTimeTrial", "TT car state class")
    b = ET.Element(tv.tag, {"id": PIKES_VSTATE, "screen_name": "vehicle_select_pikes", "state": tv.get("state")})
    if has_pikes_select:      # the state of the E4-E9 screen, built only together with that screen
        fr = one((e for e in root if e.get("id") == "935586893"), "free roam state")
        need(fr.tag == "StateScreenFreeRoamConditionsSelect", "free roam state class")
        a = ET.Element(fr.tag, {"id": PIKES_STATE, "screen_name": "pikes_peak_select"})
        root.insert(list(root).index(fr) + 1, a)
    root.insert(list(root).index(tv) + 1, b)
    return root


def build_flow(root):
    nodes = {n.get("id"): n for n in root.iter("node")}
    need(MAIN_MENU in nodes and "154927583" in nodes, "main menu flow nodes")
    need(max(int(i) for i in nodes) < 2 ** 28, "flow node ids below 2**28")
    for i in (N_SCREEN, N_VEHICLE, N_STORE, N_GHOST, N_SETUP):
        need(i not in nodes and int(i) < 2 ** 28, "free flow node id %s" % i)
    parent = {c: p for p in root.iter() for c in p}
    mm = nodes[MAIN_MENU]
    link = one((l for l in mm.findall("link") if l.get("id") == "clubs"), "main menu clubs link")
    link.set("target", N_SCREEN)
    fr = nodes["154927583"]
    holder = parent[fr]
    need(holder is parent[mm] and EVENT_DONE in nodes, "flow node layout")

    def node(nid, state, *links, children=()):
        n = ET.Element("node", {"id": nid, "state": state})
        for c in children:
            n.append(c)
        for lid, tgt, *kind in links:
            a = {"id": lid, "target": tgt}
            if kind:
                a["type"] = kind[0]
            ET.SubElement(n, "link", a)
        return n

    store = node(N_STORE, "723831251", ("back", N_VEHICLE, "back"))
    new = [
        node(N_SCREEN, PIKES_SSTATE, ("next", N_VEHICLE), ("back", MAIN_MENU, "back")),
        node(N_VEHICLE, PIKES_VSTATE, ("selected_vehicle", N_SETUP), ("back", N_SCREEN, "back"),
             ("ghost", N_GHOST), ("to_entitlement_store", N_STORE), children=[store]),
        node(N_GHOST, "2701516662", ("back", N_VEHICLE, "back")),
        node(N_SETUP, "2850968683", ("next", EVENT_DONE)),
    ]
    at = list(holder).index(fr) + 1
    for i, n in enumerate(new):
        holder.insert(at + i, n)
    return root


def build(live, out):
    """Builds the three menu files from the live system/*.bin in `live` into `out` (written there only), with
    replace.txt, build-report.json and the *.decoded.xml dumps. Returns the report. Raises MenuSourceError."""
    live, out = pathlib.Path(live), pathlib.Path(out)
    srcs = {n: (live / (n + ".bin")).read_bytes() for n in ("screens", "states", "flow")}
    has_select = {"v": False}

    def screens(root):
        has_select["v"] = location_conditions_screen(root) is not None
        return build_screens(root)

    fns = (("screens", screens), ("states", lambda r: build_states(r, has_select["v"])), ("flow", build_flow))
    built = {}
    for name, fn in fns:                       # everything is built before anything is written
        src = srcs[name]
        root = fn(read_xml(src))
        data = write_bin_xml(root, original=src)
        assert xml_semantics(read_xml(data)) == xml_semantics(root)
        built[name] = (src, root, data)
    out.mkdir(parents=True, exist_ok=True)
    lines, report = [], {}
    for name, (src, root, data) in built.items():
        (out / f"{name}.bin").write_bytes(data)
        dec = copy.deepcopy(root); ET.indent(dec)
        (out / f"{name}.decoded.xml").write_bytes(ET.tostring(dec, encoding="utf-8"))
        lines.append(f"{len(src)} {fnv64(src):016x} {name}.bin")
        report[name] = dict(original_bytes=len(src), original_fnv64=f"{fnv64(src):016x}", new_bytes=len(data))
        print(name, report[name], flush=True)
    (out / "replace.txt").write_text(
        "; size fnv64 file - the plugin replaces a loaded menu file only on an exact size+hash match\r\n"
        + "\r\n".join(lines) + "\r\n", encoding="ascii")
    report = dict(report, stages=STAGES)
    (out / "build-report.json").write_text(json.dumps(report, indent=2))
    return report


def main(argv=None):
    argv = [a for a in (sys.argv[1:] if argv is None else argv) if not a.startswith("--")]
    live = pathlib.Path(argv[0]) if argv else paths.ROOT / "work" / "live_system"
    try:
        build(live, paths.ROOT / "menu")
    except MenuSourceError as x:
        sys.exit(str(x))


if __name__ == "__main__":
    main()
