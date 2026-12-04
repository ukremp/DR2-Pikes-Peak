"""Removes reset-wall sections from the Pikes stages' resetlines.cqtc. Writes work/resets/route_N/resetlines.cqtc.

  python build_resets.py [SOURCE ARCHIVE] [TAGS]      defaults: pikes/base/usa__pikes_peak.nefs, DRES

The Pikes walls are DR1's (convert.py; Sector 1's REST widened by widen.py). DR1's DRES wall runs about 1.5 m past
the road gates (~7.5 m from the centre) on almost every stage metre, in front of the crowds (~8.8 m), and DR2
fires it at once instead of after its 15 s delay. Stock New England has no DRES at all (only REST and CRES), so
DRES is dropped; REST, CRES, SCRS and the rest stay as they are.

resetlines.cqtc v3: u32 3, u32 n, n x (u64 offset, u64 size, 4-char tag, u64 0), then the sections.
Never writes game files.
"""
import json, pathlib, struct, sys
HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
import nefs_read   # noqa: E402

import paths   # noqa: E402
POC = paths.ROOT
OUT = POC / "work" / "resets"


def drop(b, tags):
    ver, cnt = struct.unpack_from("<II", b, 0)
    assert ver == 3, ver
    secs = []
    for k in range(cnt):
        off, size = struct.unpack_from("<QQ", b, 8 + 28 * k)
        tag = b[8 + 28 * k + 16:8 + 28 * k + 20]
        assert struct.unpack_from("<Q", b, 8 + 28 * k + 20)[0] == 0
        secs.append((tag, b[off:off + size]))
    keep = [s for s in secs if s[0].decode() not in tags]
    head = 8 + 28 * len(keep)
    table, body, pos = struct.pack("<II", 3, len(keep)), b"", head
    for tag, data in keep:
        table += struct.pack("<QQ", pos, len(data)) + tag + struct.pack("<Q", 0)
        body += data; pos += len(data)
    return table + body, [t.decode() for t, _ in secs], [t.decode() for t, _ in keep]


def main():
    src = pathlib.Path(sys.argv[1]) if len(sys.argv) > 1 else POC / "pikes" / "base" / "usa__pikes_peak.nefs"
    tags = set((sys.argv[2] if len(sys.argv) > 2 else "DRES").split(","))
    a = nefs_read.Archive(src)
    items = {i["path"]: i for i in a.items()}
    rep = {}
    with a.path.open("rb") as fh:
        for slot in range(6):
            p = f"tracks/locations/usa/pikes_peak/route_{slot}/resetlines.cqtc"
            out, before, after = drop(a.read(items[p], fh), tags)
            back, _, again = drop(out, set())                          # re-reads cleanly
            assert back == out and again == after
            d = OUT / f"route_{slot}"; d.mkdir(parents=True, exist_ok=True)
            (d / "resetlines.cqtc").write_bytes(out)
            rep[f"route_{slot}"] = dict(before=before, after=after, bytes=len(out))
    (OUT / "report.json").write_text(json.dumps(rep, indent=2))
    print(json.dumps(rep, indent=1))


if __name__ == "__main__":
    main()
