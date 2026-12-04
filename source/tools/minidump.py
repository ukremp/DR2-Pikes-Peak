r"""Reads a Windows minidump (e.g. CrashRpt's crashdump.dmp): exception code and address, registers, and the
executable's return addresses found on the crashing thread's stack (exe addresses as 0x140xxxxxx, ready for Ghidra/REA).

  python minidump.py crashdump.dmp

CrashRpt keeps the dump under %LOCALAPPDATA%\CrashRpt\UnsentCrashReports\DiRT Rally 2.0_<ver>\<guid>\ only while its window
is open: copy it first, then close the window WITHOUT sending.
"""
import struct, sys

p = sys.argv[1]
b = open(p, "rb").read()
assert b[:4] == b"MDMP"
nstreams, dir_rva = struct.unpack_from("<II", b, 8)
streams = {}
for i in range(nstreams):
    t, size, rva = struct.unpack_from("<III", b, dir_rva + 12 * i)
    streams.setdefault(t, (size, rva))
# modules
mods = []
if 4 in streams:
    _, rva = streams[4]
    n = struct.unpack_from("<I", b, rva)[0]
    for i in range(n):
        o = rva + 4 + 108 * i
        base, size = struct.unpack_from("<QI", b, o)
        name_rva = struct.unpack_from("<I", b, o + 20)[0]
        ln = struct.unpack_from("<I", b, name_rva)[0]
        name = b[name_rva + 4:name_rva + 4 + ln].decode("utf-16-le")
        mods.append((base, size, name.split("\\")[-1]))
exe = next(m for m in mods if m[2].lower() == "dirtrally2.exe")


def where(a):
    for base, size, name in mods:
        if base <= a < base + size:
            if name.lower() == "dirtrally2.exe":
                return f"exe 0x{0x140000000 + a - base:x}"
            return f"{name}+0x{a - base:x}"
    return None


# memory ranges
mem = []
if 5 in streams:
    _, rva = streams[5]
    n = struct.unpack_from("<I", b, rva)[0]
    for i in range(n):
        start, size, mrva = struct.unpack_from("<QII", b, rva + 4 + 16 * i)
        mem.append((start, size, mrva))
if 9 in streams:
    _, rva = streams[9]
    n, base_rva = struct.unpack_from("<QQ", b, rva)
    off = base_rva
    for i in range(n):
        start, size = struct.unpack_from("<QQ", b, rva + 16 + 16 * i)
        mem.append((start, size, off)); off += size


def read(addr, n):
    for start, size, rva in mem:
        if start <= addr and addr + n <= start + size:
            return b[rva + addr - start: rva + addr - start + n]
    return None


_, rva = streams[6]
tid = struct.unpack_from("<I", b, rva)[0]
code, flags, rec, addr, nparams = struct.unpack_from("<IIQQI", b, rva + 8)
params = struct.unpack_from("<15Q", b, rva + 8 + 32)
ctx_size, ctx_rva = struct.unpack_from("<II", b, rva + 8 + 152)
print(f"thread {tid} code 0x{code:08x} at {where(addr)} params {[hex(x) for x in params[:nparams]]}")
ctx = b[ctx_rva:ctx_rva + ctx_size]
names = ["rax", "rcx", "rdx", "rbx", "rsp", "rbp", "rsi", "rdi", "r8", "r9", "r10", "r11", "r12", "r13", "r14", "r15"]
regs = dict(zip(names, struct.unpack_from("<16Q", ctx, 0x78)))
rip = struct.unpack_from("<Q", ctx, 0xF8)[0]
print("rip", where(rip))
for k, v in regs.items():
    w = where(v)
    print(f"  {k} = 0x{v:016x}" + (f"  ({w})" if w else ""))
rsp = regs["rsp"]
print("stack return-address candidates:")
seen = 0
for off in range(0, 0x3000, 8):
    v = read(rsp + off, 8)
    if v is None:
        break
    a = struct.unpack("<Q", v)[0]
    w = where(a)
    if w and w.startswith("exe"):
        print(f"  [rsp+0x{off:x}] {w}")
        seen += 1
        if seen > 40:
            break
