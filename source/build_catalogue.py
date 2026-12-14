"""Builds work/catalogue/base.ctpk: DR2's catalogues/base.ctpk (from game_1.dat) plus a Pikes Peak location.

Added, each cloned from New England (location 169, routes 626/628/629/630 = slots route_0/2/3/4):
  - location record "pikes_peak"
  - four route records route_0, route_2, route_3, route_4 pointing at it, with the DR1 Pikes Peak titles
    (lng_pikes_peak_route_0/2/4/6 = Full Course / Sector 1/2/3, already in the language file) and lengths
  - their per-route records: grip/surface (0x4a074a17), section markers (0xf8464c38), timing (0x562df796),
    weather mix (0x29199252). Career events (0xf4122b6a) are not copied.
  - four gravel twins of those routes, appended after them (ids +4), with surface 2 and their own region: a clone
    of the Pikes region that no menu lists, so the Pikes stage select still shows four stages. The plugin swaps the
    chosen tarmac route for its twin on gravel runs, which gives gravel its own bests and ghosts.
Every other byte of the catalogue is kept; new strings are appended to the string table and all type offsets
recomputed. The header hash field is kept. Never writes game files.

CTPK layout: 'CTPK', u32 2, u32 hash, u32 24 (string table offset), u32 type-table offset, u32 0,
@24: u32 string count + (u32 len, bytes) strings; @type-table: u32 count + (u32 type hash, u32 offset) pairs
(0xffffffff = empty); each block: u32 count + (u32 id, u32 len, protobuf message). String fields are djb2 hashes.
"""
import hashlib, json, pathlib, struct, sys
HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
from ctpk import Ctpk, fields, djb2   # noqa: E402

import paths   # noqa: E402
POC = paths.ROOT
SRC = POC / "work" / "dr2files" / "game_1.dat__catalogues__base.ctpk"
OUT = POC / "work" / "catalogue" / "base.ctpk"

LOC_T, ROUTE_T = 0x1072479a, 0xb8e12aaa
PER_ROUTE = {0x4a074a17: 2, 0xf8464c38: 2, 0x562df796: 2, 0x29199252: 3}   # type -> field holding the route id
NE_LOC = 169
LOC_NAME = "pikes_peak"
# Region (what menus call the location: name, description, picture key, map position). New England = id 37 ("usa").
REGION_T = 0x7604d91e
REGION_LINKED = (0x9e8e54a1, 0x4ecc6c1c, 0x5507ffd7, 0x8e4d068b, 0xf183ad33)   # per-region records, field 2 = region id
# Conditions (2026-11-22): the stage select lists only the two presets of the region's 0xf183ad33 record; the
# route table 0x29199252 holds weather TYPES (0xc09c7101) with weights, never presets (preset ids there crash the
# stage select). The Pikes Time of day x Conditions selectors are set by the plugin, not by this catalogue.
NE_REGION = 37
REGION_TEXT = {   # field -> string; the three lng_pikes_* texts come from the plugin's language hook
    2: LOC_NAME, 4: LOC_NAME, 12: LOC_NAME,                   # name; 12 = picture key: s_/s_..._l/panel_pikes_peak
    10: "lng_location_pikes_peak",                            # "PIKES PEAK" (in the language file)
    11: "lng_pikes_peak_desc",
    13: "lng_location_full_pikes_peak",
    19: "lng_location_pikes_peak_lowercase",
}
REGION_LAT_LON = (39, -105)        # fields 15/16 (New England 43/-77)
REGION_KIND = 5                    # field 7: 1 rally, 2 rallycross, 5 = DirtFish; kind 5 keeps Pikes out of the
                                   # Time Trial location list (the Pikes tile opens its stage select directly)
SURFACE_TARMAC = 3                 # route field 47: 1 snow, 2 gravel, 3 tarmac (Germany and Spain are 3)
SURFACE_GRAVEL = 2                 # New England's own value
# route fields 19/67: start and finish altitude (m); the stage select shows the difference. Pikes spline heights
# offset so the Full Course starts at the real 2,862 m (it then finishes at 4,280 m; the summit is 4,302 m).
ALT_OFFSET = 2862.0 - 65.87
ALTITUDE = {"route_0": (65.87, 1483.61), "route_2": (65.85, 459.02), "route_3": (421.45, 1039.91), "route_4": (967.49, 1483.61)}
# Pikes slot -> (New England route record to clone, DR1 route number for the titles, length in metres)
SLOTS = {"route_0": (626, 0, 19800.0), "route_2": (628, 2, 6700.0), "route_3": (629, 4, 6900.0), "route_4": (630, 6, 7500.0)}


def varint(v):
    out = bytearray()
    while True:
        b = v & 0x7f; v >>= 7
        if v: out.append(b | 0x80)
        else: out.append(b); return bytes(out)


def encode(fs):
    out = bytearray()
    for f, w, v in fs:
        out += varint(f << 3 | w)
        if w == 0: out += varint(v)
        elif w == 1: out += struct.pack("<Q", v)
        elif w == 5: out += struct.pack("<I", v)
        elif w == 2: out += varint(len(v)) + v
    return bytes(out)


def setf(fs, f, v):
    hit = 0
    for k, (ff, w, old) in enumerate(fs):
        if ff == f:
            fs[k] = (ff, w, v); hit += 1
    assert hit == 1, (f, hit)


def f32(x):
    return struct.unpack("<I", struct.pack("<f", x))[0]


def block_bytes(recs):
    return struct.pack("<I", len(recs)) + b"".join(struct.pack("<II", rid, len(m)) + m for rid, m in recs)


def main():
    b = SRC.read_bytes()
    c = Ctpk(b)
    for rid, m, p in c.records(ROUTE_T)[0]:          # round trip check of the protobuf encoder
        assert encode(fields(m)) == m, rid
    new_strings = [LOC_NAME] + list(REGION_TEXT.values())
    for slot, (src_id, dr1, length) in SLOTS.items():
        new_strings += [f"lng_pikes_peak_route_{dr1}", f"lng_pikes_peak_r_{dr1}_caps",
                        f"{LOC_NAME}_{slot}", f"{LOC_NAME}_{slot}_spline"]
    new_strings = [s for s in dict.fromkeys(new_strings) if s not in c.S]

    recs = {th: [(rid, m) for rid, m, p in c.records(th)[0]] for th in c.blocks}
    region_added = {}

    def add_region():
        """A region cloned from New England's, as Pikes Peak, and its per-region records. Returns its id."""
        regions = recs[REGION_T]
        rid = max(r for r, _ in regions) + 1
        fs = fields(dict(regions)[NE_REGION])
        setf(fs, 1, rid)
        setf(fs, 5, max(dict((f, v) for f, w, v in fields(m))[5] for r, m in regions) + 1)
        for f, s in REGION_TEXT.items():
            setf(fs, f, djb2(s))
        setf(fs, 15, REGION_LAT_LON[0] & 0xFFFFFFFFFFFFFFFF); setf(fs, 16, REGION_LAT_LON[1] & 0xFFFFFFFFFFFFFFFF)
        setf(fs, 7, REGION_KIND)
        regions.append((rid, encode(fs)))
        for th in REGION_LINKED:
            lst = recs[th]; nxt = max(r for r, _ in lst) + 1; added = []
            for lid, m in list(lst):
                fs = fields(m)
                if dict((f, v) for f, w, v in fs).get(2) == NE_REGION:
                    setf(fs, 1, nxt); setf(fs, 2, rid); added.append((nxt, encode(fs))); nxt += 1
            lst.extend(added); region_added[hex(th)] = region_added.get(hex(th), 0) + len(added)
        return rid

    region_id = add_region()
    # location
    locs = recs[LOC_T]
    ne = dict(locs)[NE_LOC]
    loc_id = max(r for r, _ in locs) + 1
    fs = fields(ne)
    setf(fs, 1, loc_id); setf(fs, 3, djb2(LOC_NAME)); setf(fs, 9, djb2(LOC_NAME))
    locs.append((loc_id, encode(fs)))
    report = dict(location_id=loc_id, region_id=region_id, region_records=region_added, routes={}, per_route={},
                  gravel_routes={})
    # routes
    routes = recs[ROUTE_T]
    rmap = dict(routes)
    next_route = max(r for r, _ in routes) + 1
    new_route_ids = {}
    for slot, (src_id, dr1, length) in SLOTS.items():
        fs = fields(rmap[src_id])
        assert dict((f, v) for f, w, v in fs)[12] == NE_LOC and dict((f, v) for f, w, v in fs)[13] == djb2(slot)
        rid = next_route; next_route += 1
        setf(fs, 1, rid); setf(fs, 2, djb2(LOC_NAME)); setf(fs, 48, djb2(LOC_NAME)); setf(fs, 12, loc_id)
        setf(fs, 15, f32(length))
        setf(fs, 19, f32(ALTITUDE[slot][0] + ALT_OFFSET)); setf(fs, 67, f32(ALTITUDE[slot][1] + ALT_OFFSET))
        setf(fs, 47, SURFACE_TARMAC)
        setf(fs, 17, djb2(f"lng_pikes_peak_route_{dr1}")); setf(fs, 18, djb2(f"lng_pikes_peak_r_{dr1}_caps"))
        setf(fs, 5, region_id)                                            # region
        setf(fs, 74, djb2(f"{LOC_NAME}_{slot}"))                          # loading screen, _s/_l pictures, _sa map
        setf(fs, 75, djb2(f"{LOC_NAME}_{slot}_spline"))                   # loading-screen route overlay
        routes.append((rid, encode(fs)))
        new_route_ids[src_id] = rid
        report["routes"][slot] = dict(id=rid, cloned_from=src_id, title=f"lng_pikes_peak_route_{dr1}", length_m=length)
    # gravel twins: after the tarmac routes, in their own unlisted region
    gravel_region = add_region()
    gravel_ids = {}
    for slot, (src_id, dr1, length) in SLOTS.items():
        fs = fields(dict(routes)[new_route_ids[src_id]])
        setf(fs, 1, next_route); setf(fs, 5, gravel_region); setf(fs, 47, SURFACE_GRAVEL)
        routes.append((next_route, encode(fs)))
        gravel_ids[src_id] = next_route
        report["gravel_routes"][slot] = next_route; next_route += 1
    report["gravel_region_id"] = gravel_region
    # per-route records: the tarmac routes' first, then the gravel twins'
    for th, rf in PER_ROUTE.items():
        lst = recs[th]
        nxt = max(r for r, _ in lst) + 1
        added = []
        for ids in (new_route_ids, gravel_ids):
            for rid, m in list(lst):
                fs = fields(m)
                ref = dict((f, v) for f, w, v in fs).get(rf)
                if ref in ids:
                    setf(fs, 1, nxt); setf(fs, rf, ids[ref])
                    added.append((nxt, encode(fs))); nxt += 1
        lst.extend(added)
        report["per_route"][hex(th)] = len(added)
    # ---- write
    strings = c.S + new_strings
    sbytes = struct.pack("<I", len(strings)) + b"".join(struct.pack("<I", len(s)) + s.encode("latin1") for s in strings)
    type_off = 24 + len(sbytes)
    order = [h for h, o in sorted(c.T, key=lambda t: t[1]) if o != 0xffffffff]   # keep original block order
    table_len = 4 + 8 * len(c.T)
    pos = type_off + table_len
    offsets, blobs = {}, []
    for h in order:
        if h in (LOC_T, ROUTE_T, REGION_T) or h in PER_ROUTE or h in REGION_LINKED:
            blob = block_bytes(recs[h])
        else:
            o, e = c.blocks[h]; blob = b[o:e]
        offsets[h] = pos; blobs.append(blob); pos += len(blob)
    table = struct.pack("<I", len(c.T)) + b"".join(struct.pack("<II", h, offsets.get(h, 0xffffffff) if o != 0xffffffff else 0xffffffff)
                                                  for h, o in c.T)
    header = b"CTPK" + struct.pack("<IIIII", *struct.unpack_from("<II", b, 4), 24, type_off, 0)
    out = header + sbytes + table + b"".join(blobs)
    # ---- verify
    d = Ctpk(out)
    assert d.S[:len(c.S)] == c.S and d.S[len(c.S):] == new_strings
    for h in c.blocks:
        if not (h in (LOC_T, ROUTE_T, REGION_T) or h in PER_ROUTE or h in REGION_LINKED):
            assert d.b[d.blocks[h][0]:d.blocks[h][1]] == b[c.blocks[h][0]:c.blocks[h][1]], hex(h)
    assert [r for r, m, p in d.records(ROUTE_T)[0]][-8:] == list(new_route_ids.values()) + list(gravel_ids.values())
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_bytes(out)
    report.update(new_strings=new_strings, bytes=len(out), sha256=hashlib.sha256(out).hexdigest(),
                  source_sha256=hashlib.sha256(b).hexdigest())
    (OUT.parent / "build-report.json").write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
