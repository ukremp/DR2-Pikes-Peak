"""The gravel surface of Pikes Peak: shared pieces of build_gravel.py.

Gravel runs load the stage unchanged except for a few files the plugin (E15) redirects to gravel copies under
GRAVEL_PREFIX inside pikes_frontend.nefs. This module makes those copies:

  collision   route_N/track.jpk with the road's surface codes changed to gravel (remap_jpk). Only the 4-byte
              material codes of each leaf change; geometry, sizes and every other byte stay as they are.
"""
import collections
import struct

GRAVEL_PREFIX = "tracks/locations/usa/pikes_peak/gravel/"
STAGE_PREFIX = "tracks/locations/usa/pikes_peak/"
# The location-relative files the plugin redirects on a gravel run (plugin_src/redirect.h holds the same list).
REDIRECTED = tuple(f"route_{n}/track.jpk" for n in range(6))

# DR2 surface codes (game_1.dat surface_materials.xml). The road of the tarmac stage becomes medium gravel, the
# surface of DiRT Rally's own gravel Pikes (pikes_peak_historic_02), which the game turns wet (GMW+) in the rain.
ROAD_CODES = {
    b"TSD+": b"GMD+",   # TARMAC_SMOOTHDRY -> GRAV_MEDDRY
    b"TRD+": b"GMD+",   # TARMAC_ROUGHDRY  -> GRAV_MEDDRY
    b"CON+": b"GMD+",   # CONCRETE         -> GRAV_MEDDRY (DiRT Rally's gravel Pikes has almost none: it was road)
}
CODES_AT, CODE_COUNT = 0x34, 8          # each leaf's material code table


def _leaves(d):
    """(offset, size) of every collision leaf, as convert.convert_collision walks them (qt.info skipped)."""
    n = struct.unpack_from("<I", d, 8)[0]
    for k in range(n):
        nm, sz, off, _ = struct.unpack_from("<IIII", d, 0x20 + k * 32)
        if d[nm:d.index(b"\0", nm)] == b"qt.info":
            continue
        yield off, sz


def remap_jpk(data, table):
    """Returns (new track.jpk bytes, Counter of rewritten code slots by source code)."""
    out = bytearray(data)
    counts = collections.Counter()
    for off, sz in _leaves(data):
        assert sz >= CODES_AT + 4 * CODE_COUNT
        for j in range(CODE_COUNT):
            at = off + CODES_AT + 4 * j
            code = bytes(out[at:at + 4])
            if code in table:
                out[at:at + 4] = table[code]
                counts[code] += 1
    assert len(out) == len(data)
    return bytes(out), counts


def code_use(data):
    """Counter of material code slots over all leaves."""
    c = collections.Counter()
    for off, _ in _leaves(data):
        for j in range(CODE_COUNT):
            at = off + CODES_AT + 4 * j
            c[bytes(data[at:at + 4])] += 1
    return c
