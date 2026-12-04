"""Offline checks on the converted stage files, against DR2's shader pack and DR1 sources. Read-only."""
import collections, pathlib, re, struct, subprocess, sys, zlib
WIDEN_REST = ("route_2",)   # keep in step with convert.WIDEN_REST
DROP_RESETS = ()   # keep in step with convert.DROP_RESETS
HERE = pathlib.Path(__file__).parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import numpy as np
import ptree
import paths
STAGE = HERE / "stage"
CACHE = paths.ROOT / "cache"
PP = paths.DR1 / "tracks/locations/usa/pikes_peak"
fails = []


def check(ok, msg):
    print(("PASS " if ok else "FAIL ") + msg)
    if not ok:
        fails.append(msg)


pack, _ = ptree.parse((CACHE / "dr2_shaderpack.pssg").read_bytes())
pack_groups = {g.s("id").lower().replace(".fx", ""): g for g in pack.of("SHADERGROUP")}
prog = {p.s("id"): p for p in pack.of("SHADERPROGRAM")}


def isgn(code):
    code = bytes(code)
    i = code.find(b"DXBC")
    code = code[i:]
    n = struct.unpack_from("<I", code, 28)[0]
    for j in range(n):
        o = struct.unpack_from("<I", code, 32 + j * 4)[0]
        if code[o:o + 4] == b"ISGN":
            base = o + 8
            cnt = struct.unpack_from("<I", code, base)[0]
            res = set()
            for k in range(cnt):
                e = base + 8 + k * 24
                nm, ix, sv = struct.unpack_from("<III", code, e)
                if sv == 0:
                    res.add(code[base + nm:code.index(b"\0", base + nm)].decode() + str(ix))
            return res
    return set()


def required_inputs(fx):
    g = pack_groups[fx.lower().replace(".fx", "")]
    need = set()
    for k in g.kids:
        if k.t == "SHADERGROUPPASS":
            p = prog.get(k.s("vertexProgram", "").lstrip("#"))
            if p:
                for c in p.kids:
                    for d in c.kids or []:
                        if d.t == "SHADERPROGRAMCODEBLOCK":
                            need |= isgn(d.data)
    return need


SEM = {"Vertex": "POSITION", "Color": "COLOR", "ST": "TEXCOORD", "Normal": "NORMAL", "Tangent": "TANGENT", "Binormal": "BINORMAL"}


def check_scene(name, extra_tex=None):
    b = (STAGE / name).read_bytes()
    root, sc = ptree.parse(b)
    check(struct.unpack_from(">I", b, 4)[0] == len(b) - 8, f"{name}: PSSG size field")
    ids = collections.Counter(n.s("id") for n in root.walk() if n.get("id") is not None)
    dup = [k for k, v in ids.items() if v > 1]
    check(not dup, f"{name}: unique ids ({len(ids)} ids, duplicates {dup[:4]})")
    missing = collections.Counter()
    for n in root.walk():
        for k, v in n.attrs:
            if k in ("shader", "indices", "source", "dataBlock", "shaderGroup", "texture") and len(v) > 5:
                r = v[4:].decode("utf8")
                if r.startswith("#") and r[1:] not in ids:
                    missing[(k, re.sub(r"\d+", "N", r)[:32])] += 1
    print(f"     unresolved refs: {missing.most_common(8)}")
    groups = {g.s("id"): g for g in root.of("SHADERGROUP")}
    bad = 0
    for si in root.of("SHADERINSTANCE"):
        g = groups[si.s("shaderGroup").lstrip("#")]
        nd = sum(1 for k in (g.kids or []) if k.t == "SHADERINPUTDEFINITION")
        for k in si.kids or []:
            if k.t == "SHADERINPUT" and k.u("parameterID") >= nd:
                bad += 1
        if si.kids is not None and si.u("parameterSavedCount") != sum(1 for k in si.kids if k.t == "SHADERINPUT"):
            bad += 1
    check(bad == 0, f"{name}: shader inputs in range")
    for fx in groups:
        check(fx.lower().replace(".fx", "") in pack_groups, f"{name}: {fx} exists in DR2 shader pack")
    inst = {n.s("id"): n.s("shaderGroup").lstrip("#") for n in root.of("SHADERINSTANCE")}
    src = {n.s("id"): n for n in root.of("RENDERDATASOURCE")}
    blocks = {n.s("id"): n for n in root.of("DATABLOCK")}
    per = collections.defaultdict(collections.Counter)
    short = collections.Counter()
    cache = {}
    for r in root.of("RENDERSTREAMINSTANCE"):
        fx = inst[r.s("shader").lstrip("#")]
        for k in r.kids:
            if k.t != "RENDERINSTANCESOURCE":
                continue
            rds = src[k.s("source").lstrip("#")]
            have = collections.Counter()
            count = set()
            for st in rds.kids:
                if st.t != "RENDERSTREAM":
                    continue
                db = blocks[st.s("dataBlock").lstrip("#")]
                count.add(db.u("elementCount"))
                ds = [d for d in db.kids if d.t == "DATABLOCKSTREAM"][st.u("subStream")]
                rt = ds.s("renderType")
                have[rt] += 1
            got = {f"{SEM[rt]}{i}" for rt, c in have.items() for i in range(c)}
            need = cache.setdefault(fx, required_inputs(fx))
            miss = need - got
            if miss:
                short[(fx, tuple(sorted(miss)))] += 1
            if len(count) > 1:
                short[(fx, "element-count mismatch")] += 1
            if rds.u("streamCount") != sum(1 for s in rds.kids if s.t == "RENDERSTREAM"):
                short[(fx, "streamCount mismatch")] += 1
    check(not short, f"{name}: vertex streams meet every DR2 vertex shader pass {short.most_common(6)}")
    tex = collections.Counter(n.s("texelFormat") for n in root.of("TEXTURE"))
    print(f"     texture formats {dict(tex)}")
    for t in root.of("TEXTURE"):
        blk = next(k for k in t.kids if k.t == "TEXTUREIMAGEBLOCK")
        d = blk.kids[0]
        if blk.u("size") != len(d.data):
            check(False, f"{name}: texture {t.s('id')} size attr")
            break
    print(f"     node types kept: PNTEXTURESCALING {len(root.of('PNTEXTURESCALING'))}, USERDATA {len(root.of('USERDATA'))}")
    return root


t = check_scene("tracksplit.pssg")
low = [n for n in t.of("TEXTURE") if n.s("id").startswith("low_")]
check(all(n.u("width") >= 256 for n in low), f"low-res LOD textures restored ({len(low)})")
for _rt in [r for r in ("route_0", "route_2", "route_4", "route_6") if (STAGE / r / "routesplit.pssg").exists()]:
    check_scene(f"{_rt}/routesplit.pssg")

for RT in ("route_0", "route_2", "route_4", "route_6"):
    print("-- " + RT)
    d1 = (PP / RT / "track.jpk").read_bytes()
    d2 = (STAGE / RT / "track.jpk").read_bytes()
    n = struct.unpack_from("<I", d2, 8)[0]
    check(n == struct.unpack_from("<I", d1, 8)[0], "collision: same leaf count")
    errs = []
    up = tot = 0
    for k in range(n):
        nm, sz, off, sz2 = struct.unpack_from("<IIII", d2, 0x20 + k * 32)
        nm1, sz1, off1, _ = struct.unpack_from("<IIII", d1, 0x20 + k * 32)
        if d2[nm:nm + 7] == b"qt.info":
            check(d2[off:off + sz] == d1[off1:off1 + sz1], "collision: qt.info unchanged")
            continue
        assert off % 16 == 0 and sz == sz2 and off + sz <= len(d2)
        nt, nv, m, voff, s2, toff, s4 = struct.unpack_from("<iiiiiii", d2, off + 24)
        assert nt > 0 and nv > 0 and voff == 0x90 and d2[off + 0x60:off + 0x64] == b"VCQT"
        assert s2 == voff + 16 * nv and sz - s4 >= 0
        nt1, nv1, _, v1, s21, t1, s41 = struct.unpack_from("<iiiiiii", d1, off1 + 24)
        assert nt == -nt1 and nv == -nv1
        assert d2[off + s2:off + sz] == d1[off1 + s21:off1 + sz1], "topology bytes changed"
        assert d2[off:off + 24] == d1[off1:off1 + 24] and d2[off + 0x34:off + 0x54] == d1[off1 + 0x34:off1 + 0x54]
        bias = np.array(struct.unpack_from("<3f", d2, off + 0x70), dtype=np.float64)
        scale = np.array(struct.unpack_from("<3f", d2, off + 0x80), dtype=np.float64)
        v = np.frombuffer(d2, dtype="<f4", count=nv * 4, offset=off + voff).reshape(-1, 4)[:, :3].astype(np.float64) * scale + bias
        raw = np.frombuffer(d1, dtype=np.uint8, count=nv * 8, offset=off1 + v1).reshape(-1, 8).astype(np.float64)
        bb = np.array(struct.unpack_from("<6f", d1, off1), dtype=np.float64)
        ref = np.c_[bb[0] + (raw[:, 0] * 65536 + raw[:, 1] * 256 + raw[:, 2]) * 5.9604645e-08 * (bb[3] - bb[0]),
                    bb[1] + (raw[:, 3] * 256 + raw[:, 4]) * 1.5258789e-05 * (bb[4] - bb[1]),
                    bb[2] + (raw[:, 5] * 65536 + raw[:, 6] * 256 + raw[:, 7]) * 5.9604645e-08 * (bb[5] - bb[2])]
        errs.append(np.abs(v - ref).max())
        tt = np.frombuffer(d2, dtype=np.uint8, count=nt * 4, offset=off + toff).reshape(-1, 4).astype(np.int64)
        b0 = tt[:, 0] * 4 + (tt[:, 1] >> 6)
        i1, i2 = b0 + tt[:, 2], b0 + tt[:, 3]
        assert i1.max() < nv and i2.max() < nv and b0.max() < nv
        nr = np.cross(v[i1] - v[b0], v[i2] - v[b0])
        up += (np.abs(nr[:, 1]) / (np.linalg.norm(nr, axis=1) + 1e-9) > 0.5).sum()
        tot += nt
    check(max(errs) < 0.01, f"collision: re-encoded vertices match DR1 decode, worst error {max(errs)*1000:.2f} mm over {tot:,} triangles")
    print(f"     upward-facing triangles {up/tot:.3f} (stock DR2 control 0.920)")

    # resets
    b = (STAGE / RT / "resetlines.cqtc").read_bytes()
    src = (PP / RT / "resetlines.cqtc").read_bytes()
    ver, cnt = struct.unpack_from("<II", b, 0)
    check(ver == 3, "resets: version 3")
    ok = True
    widened = RT in WIDEN_REST
    src_secs = []
    for i in range(struct.unpack_from("<I", src, 4)[0]):
        o1, s1 = struct.unpack_from("<QQ", src, 8 + i * 20)
        src_secs.append((src[8 + i * 20 + 16:8 + i * 20 + 20], src[o1:o1 + s1]))
    kept = [x for x in src_secs if x[0] not in DROP_RESETS]
    ok &= cnt == len(kept)
    for i in range(min(cnt, len(kept))):
        off, size = struct.unpack_from("<QQ", b, 8 + i * 28)
        tag = b[8 + i * 28 + 16:8 + i * 28 + 20]
        ok &= tag == kept[i][0] and tag not in DROP_RESETS
        if not (widened and tag == b"REST"):
            ok &= b[off:off + size] == kept[i][1]
    gone = sorted({t.decode() for t, _ in src_secs if t in DROP_RESETS})
    check(ok and off + size == len(b), f"resets: {cnt} sections byte-identical to DR1" + (" except the widened REST" if widened else "") + f", dropped {gone}")
    if widened:
        r = subprocess.run([sys.executable, "-X", "utf8", str(HERE / "check_rest.py")], capture_output=True, text=True, cwd=str(HERE))
        check(r.returncode == 0, "resets: widened REST passes check_rest.py")
print("FAILURES:" if fails else "ALL CHECKS PASSED", fails)
sys.exit(1 if fails else 0)
