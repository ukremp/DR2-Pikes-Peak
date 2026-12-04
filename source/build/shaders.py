"""Disassemble terrain shaders from both packs with D3DCompiler_47 and summarise inputs. Read-only."""
import ctypes, pathlib, re, struct, sys, zlib, collections
HERE = pathlib.Path(__file__).parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
import ptree
import paths
OUT = HERE / "dis"
OUT.mkdir(exist_ok=True)
CACHE = paths.ROOT / "cache"
D1 = paths.DR1
d = ctypes.WinDLL(r"C:\Windows\System32\D3DCompiler_47.dll")


def dis(code):
    code = bytes(code)
    i = code.find(b"DXBC")
    code = code[i:]
    size = struct.unpack_from("<I", code, 24)[0]
    blob = ctypes.c_void_p()
    hr = d.D3DDisassemble(code, ctypes.c_size_t(size), 0, None, ctypes.byref(blob))
    if hr != 0:
        return f"failed {hr:#x}"
    vt = ctypes.cast(ctypes.cast(blob, ctypes.POINTER(ctypes.c_void_p))[0], ctypes.POINTER(ctypes.c_void_p))
    ptrf = ctypes.CFUNCTYPE(ctypes.c_void_p, ctypes.c_void_p)(vt[3])
    szf = ctypes.CFUNCTYPE(ctypes.c_size_t, ctypes.c_void_p)(vt[4])
    return ctypes.string_at(ptrf(blob), szf(blob)).decode("latin1")


sp1 = (D1 / "shaderpack/dx11/shaderpack.pssg").read_bytes()
if sp1[:2] == b"\x1f\x8b":
    sp1 = zlib.decompress(sp1, 31)
sp2 = (CACHE / "dr2_shaderpack.pssg").read_bytes()


def load(b):
    root, _ = ptree.parse(b)
    groups = {g.s("id").lower().replace(".fx", ""): g for g in root.of("SHADERGROUP")}
    prog = {p.s("id"): p for p in root.of("SHADERPROGRAM")}
    return groups, prog


G1, P1 = load(sp1)
G2, P2 = load(sp2)


def prog_code(p):
    for c in p.kids:
        for k in c.kids or []:
            if k.t == "SHADERPROGRAMCODEBLOCK":
                return k.data


def show(label, groups, prog, fx):
    g = groups[fx]
    passes = [k for k in g.kids if k.t == "SHADERGROUPPASS"]
    print(f"\n== {label} {fx}: {len(passes)} passes; masks {[k.u('passConfigMaskLow') for k in passes][:12]}")
    res = {}
    for i, k in enumerate(passes[:12]):
        fp = k.s("fragmentProgram", "").lstrip("#")
        vp = k.s("vertexProgram", "").lstrip("#")
        res[i] = (fp, vp)
    # main colour pass: the largest fragment program
    best = max(res, key=lambda i: len(prog_code(prog[res[i][0]]) or b"") if res[i][0] in prog else 0)
    fp, vp = res[best]
    ps = dis(prog_code(prog[fp]))
    vs = dis(prog_code(prog[vp]))
    (OUT / f"{label}_{fx}_ps.txt").write_text(ps)
    (OUT / f"{label}_{fx}_vs.txt").write_text(vs)
    print(f" chosen pass {best} mask {passes[best].u('passConfigMaskLow')} ps {len(ps)} chars, {ps.count(chr(10))} lines; vs {vs.count(chr(10))} lines")
    tex = re.findall(r"//\s+(\S+)\s+texture\s+\S+\s+\S+\s+t(\d+)\s", ps)
    print(" textures:", tex)
    samples = re.findall(r"^\s*\d+:\s+(sample\S*)\s+(\S+)\s+(\S+),\s*(t\d+)\.(\S+)", ps, re.M)
    print(" samples:", [(s[4], s[3], s[1], s[2]) for s in samples][:40])
    return ps, vs


for fx in ("terrain_road",):
    p1, v1 = show("DR1", G1, P1, fx)
    p2, v2 = show("DR2", G2, P2, fx)
    for label, ps, vs in (("DR1", p1, v1), ("DR2", p2, v2)):
        sig = re.search(r"// Input signature:.*?(?=// Output)", ps, re.S)
        print(f"\n{label} PS input signature:\n{sig.group(0) if sig else None}")
        print(f"{label} VS outputs:\n" + "\n".join(l for l in vs.splitlines() if re.match(r"\s*dcl_(input|output)", l)))
