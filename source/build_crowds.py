"""Converts DR1 Pikes Peak crowds (route_N/crowd_standing2.bin) to DR2's layout. Writes work/crowd/route_N/.

Both files hold crowd LINES (spots along the road, switched on by each stage's track.vis by their index:
track.vis header +0x50 = line count, so DR1's order and count are kept) and the PEOPLE standing on them.

DR1:  u32 12, u32 36, u32 people-section offset, f32 grid x0, z0, cell w, h (20 m), u32 W, H,
      u32 nlines, u32 lines offset (48), u32 nlines; lines x40: u32 index, u32 id, u32 head count, u32 flags,
      f32 start xyz, end xyz;
      people section: u32 ntypes, u32 npeople, u32 table offset, u32 0, ... ; table x16: u32 name offset,
      u32 count, u32 items offset, u32 count; item x36: f32 sin, cos, x, y, z, u32 0, u32 line index, u32, f32.
DR2:  u32[24] preamble: 0,96,0,120,0,32,0,1, 0 x10, people offset, 0, npeople, walkers offset, 0, nwalkers;
      @96: f32 grid x0, z0, cell w, h, u32 W, H; @120: u32 lines offset (132), u32 0, u32 nlines;
      lines x40 (same layout as DR1); people x76: u32 type hash (crowds_references.xml reference_id), u32 x7
      (flags, 0 for ordinary spectators), u32 line index, u32 x2, f32 sin, cos, x, y, z, u32 x3;
      walkers: x100 entries + paths. Stock files end with one extra whole-location line for the walkers
      (counted in track.vis). DR1 has no walkers, so none are written and no extra line is added.

DR1 character names -> DR2 crowd types; a type over its max_instances (crowds_references.xml) falls back to
'standard'. Never writes game files.
"""
import collections, json, pathlib, re, struct

import paths
POC = paths.ROOT
DR1 = paths.DR1 / "tracks/locations/usa/pikes_peak"
REFS = POC / "work" / "grass_crowd" / "dr2" / "crowds_references.xml"      # the Pikes archive's (New England's)
OUT = POC / "work" / "crowd"
SLOTS = {0: 0, 1: 0, 2: 2, 3: 4, 4: 6, 5: 2}     # Pikes route slot -> DR1 route (checked against track.vis)
TYPE = [(r"^(m|f)_cr$", "standard"), (r"static", "static"), (r"photographer", "photographer"),
        (r"marshal", "marshal"), (r"cameraman", "cameraman"), (r"flare", "flare")]


def read_dr1(path):
    b = path.read_bytes()
    v, hs, po = struct.unpack_from("<3I", b, 0)
    assert (v, hs) == (12, 36), (v, hs)
    grid = struct.unpack_from("<4f2I", b, 12)
    n, lo, n2 = struct.unpack_from("<3I", b, 0x24)
    assert n == n2 and lo == 48 and lo + 40 * n == po
    lines = [struct.unpack_from("<4I6f", b, lo + 40 * i) for i in range(n)]
    assert [l[0] for l in lines] == list(range(n))
    ntypes, npeople, tab = struct.unpack_from("<3I", b, po)
    people = []
    for t in range(ntypes):
        so, cnt, io, cnt2 = struct.unpack_from("<4I", b, tab + 16 * t)
        assert cnt == cnt2
        name = b[so:b.index(b"\0", so)].decode()
        for k in range(cnt):
            s, c, x, y, z, _, line, _, _ = struct.unpack_from("<5f3If", b, io + 36 * k)
            assert line < n
            people.append((name, s, c, x, y, z, line))
    assert len(people) == npeople
    return grid, lines, people


def main():
    xml = REFS.read_text(encoding="utf-8-sig")
    ref = {m.group(2): (int(m.group(1)), int(m.group(3))) for m in
           re.finditer(r'reference_id="(\d+)" filename="([^"]+)"[^>]*max_instances="(\d+)"', xml)}
    rep = {}
    for slot, r in SLOTS.items():
        grid, lines, people = read_dr1(DR1 / f"route_{r}" / "crowd_standing2.bin")
        used = collections.Counter(); out_people = []; names = collections.Counter()
        for name, s, c, x, y, z, line in people:
            t = next((dst for pat, dst in TYPE if re.search(pat, name)), "standard")
            if used[t] >= ref[t][1]:
                t = "standard"
            used[t] += 1; names[(name, t)] += 1
            out_people.append((t, s, c, x, y, z, line))
        out_people.sort(key=lambda p: list(ref).index(p[0]))           # grouped by type, stable
        # Stock DR2 lines: head count == people on the line, flags 0 (16 only on the walker line). DR1's Sector 1/2
        # files end with a flag-1 line (1 head, nobody on it) and put an extra person on line 0; DR2 took flag 1
        # for something else (crash creating a runner organism), so flags are cleared and counts made exact.
        on_line = collections.Counter(p[6] for p in out_people)
        fixed = [(l[0], l[1], on_line[l[0]], 0) + tuple(l[4:]) for l in lines]
        changed = sum(1 for a, b in zip(lines, fixed) if a[:4] != b[:4])
        lines = fixed
        assert used["standard"] <= ref["standard"][1]
        n = len(lines)
        lines_off = 132
        people_off = lines_off + 40 * n
        walkers_off = people_off + 76 * len(out_people)
        pre = [0, 96, 0, 120, 0, 32, 0, 1] + [0] * 10 + [people_off, 0, len(out_people), walkers_off, 0, 0]
        b = bytearray(struct.pack("<24I", *pre))
        b += struct.pack("<4f2I", *grid)
        b += struct.pack("<3I", lines_off, 0, n)
        assert len(b) == lines_off
        for l in lines:
            b += struct.pack("<4I6f", *l)
        for t, s, c, x, y, z, line in out_people:
            b += struct.pack("<8I3I5f3I", ref[t][0], 0, 0, 0, 0, 0, 0, 0, line, 0, 0, s, c, x, y, z, 0, 0, 0)
        assert len(b) == walkers_off
        d = OUT / f"route_{slot}"; d.mkdir(parents=True, exist_ok=True)
        (d / "crowd_standing2.bin").write_bytes(bytes(b))
        rep[f"route_{slot}"] = dict(dr1_route=r, lines=n, people=len(out_people), types=dict(used), lines_fixed=changed,
                                    mapping={f"{a}->{t}": k for (a, t), k in sorted(names.items())}, bytes=len(b))
    (OUT / "report.json").write_text(json.dumps(rep, indent=2))
    print(json.dumps({k: {kk: v[kk] for kk in ("dr1_route", "lines", "people", "types")} for k, v in rep.items()}, indent=1))


if __name__ == "__main__":
    main()
