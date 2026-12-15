r"""Builds a release: the package zip, the app, and manifest.json.

Usage: python release/make_release.py VERSION [--owner NAME] [--root DIR] [--no-build]

Writes dist/pikes-peak-<VERSION>.zip and dist/PikesPeakInstaller.exe and updates manifest.json (mod version, package
URL and SHA-256, expected output hashes, disk space, minutes, Python files, app version/URL/SHA-256, plugin hashes).

--owner   the GitHub account that hosts DR2-Pikes-Peak (default "owner", a placeholder). It goes into every URL, the
          LICENSE copyright line and installer/src/AppInfo.cs (ManifestUrl). When LICENSE or AppInfo.cs had to be
          changed for it, the run stops there: commit both, then run the same command again.
--root    the repository folder (default: this script's repository). Used by the tests.
--no-build  use installer/bin/PikesPeakInstaller.exe as it is; its manifest URL must name --owner. Otherwise the app
          is rebuilt with installer/build.cmd.

The package is made from the committed files (HEAD), never from the working tree: source/ (without legacy/, caches
and the old Patch-ResetLines.ps1 game-file patcher), pikes_plugin.ini (from release/pikes_plugin.default.ini),
README.md, LICENSE and THIRD_PARTY_NOTICES.md; plus plugin/xinput9_1_0.dll, which is not
in git. Uncommitted changes to those files or to installer/ stop the release. Reference values (the accepted
from-scratch build) come from release/reference.json.

Nothing is written to dist/ or manifest.json when anything fails, including any lint finding in the repository, the
package or the app, and a missing or empty .lint-private.txt: the exit code is then non-zero.
"""
import argparse
import hashlib
import io
import json
import pathlib
import re
import subprocess
import sys
import tarfile
import zipfile

HERE = pathlib.Path(__file__).resolve().parent
if str(HERE.parent) not in sys.path:
    sys.path.insert(0, str(HERE.parent))
from release import lint  # noqa: E402

REPO_NAME = "DR2-Pikes-Peak"
DLL = "xinput9_1_0.dll"
EXE = "PikesPeakInstaller.exe"
PLUGIN_MARKER = b"Pikes Peak plugin"
DR2_APP_ID = 690790
DR1_APP_ID = 310560
ZERO = "0" * 64
ZIP_TIME = (2026, 1, 1, 0, 0, 0)   # fixed, so the same files give the same zip
VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
OWNER_RE = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})$")
MANIFEST_URL_RE = re.compile(r'(ManifestUrl = "https://raw\.githubusercontent\.com/)([^/"]+/[^/"]+)(/)')
APP_VERSION_RE = re.compile(r'public const string Version = "(\d+\.\d+\.\d+)";')
SHA_RE = re.compile(r"^[0-9A-F]{64}$")
# Inside source/: never packaged even if git does not ignore them.
SKIP_DIRS = {"legacy", "__pycache__", "stage", "output"}
SKIP_EXTS = {".pyc", ".nefs", ".bin"}
SKIP_NAMES = {"patch-resetlines.ps1"}    # patches game_2_1.dat: never in a package (spec 5.4)
LICENSE_RE = re.compile(r"^(Copyright \(c\) \d{4} )([^\r\n]+?)([ \t]*\r?)$", re.M)
PRIVATE_NAME = ".lint-private.txt"
# (name in the zip, committed file) besides source/
PACKAGE_FILES = [("pikes_plugin.ini", "release/pikes_plugin.default.ini"), ("README.md", "README.md"),
                 ("LICENSE", "LICENSE"), ("THIRD_PARTY_NOTICES.md", "THIRD_PARTY_NOTICES.md")]
# Committed paths the release is made from: uncommitted changes there stop it.
CLEAN_PATHS = ["source"] + [f for _, f in PACKAGE_FILES] + ["installer"]


class ReleaseError(Exception):
    pass


def manifest_url(owner):
    return "https://raw.githubusercontent.com/%s/%s/main/manifest.json" % (owner, REPO_NAME)


def download_url(owner, version, name):
    return "https://github.com/%s/%s/releases/download/v%s/%s" % (owner, REPO_NAME, version, name)


def sha256(data):
    return hashlib.sha256(data).hexdigest().upper()


def read_json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as e:
        raise ReleaseError("cannot read %s: %s" % (path, e))


def git_files(root):
    """Files git would track in the working tree (tracked plus untracked, minus ignored): what the repo lint reads."""
    out = git(root, "ls-files", "-z", "-co", "--exclude-standard")
    return sorted({n for n in out.decode("utf-8").split("\0") if n and (root / n).is_file()})


def git(root, *args):
    try:
        return subprocess.run(["git", "-c", "core.quotepath=off", "-c", "core.autocrlf=false"] + list(args),
                              cwd=str(root), capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError) as e:
        err = getattr(e, "stderr", b"") or b""
        raise ReleaseError("git %s failed in %s: %s" % (args[0], root, err.decode("utf-8", "replace").strip() or e))


def uncommitted(root):
    """Tracked files under CLEAN_PATHS that differ from HEAD (staged or not)."""
    out = git(root, "status", "--porcelain", "-z", "--untracked-files=no", "--", *CLEAN_PATHS)
    tokens, paths = out.decode("utf-8").split("\0"), set()
    while tokens:
        e = tokens.pop(0)
        if len(e) > 3:
            paths.add(e[3:])
            if e[0] in "RC" and tokens:   # a rename or copy: the next token is its old path
                paths.add(tokens.pop(0))
    return sorted(paths)


def committed_files(root):
    """{path: bytes} of CLEAN_PATHS' package part as committed in HEAD (the blobs, no line-ending conversion)."""
    tar = git(root, "archive", "--format=tar", "HEAD", "--", "source", *[f for _, f in PACKAGE_FILES])
    files = {}
    with tarfile.open(fileobj=io.BytesIO(tar)) as t:
        for m in t.getmembers():
            if m.isfile():
                files[m.name] = t.extractfile(m).read()
    return files


def keep_source(rel):
    parts = rel.split("/")
    return not (any(p in SKIP_DIRS for p in parts[1:-1]) or parts[-1].lower() in SKIP_NAMES
                or pathlib.PurePosixPath(rel).suffix.lower() in SKIP_EXTS)


def package_entries(root, committed, dll_bytes):
    """[(name in the zip, bytes)] in zip order."""
    entries = [(rel, data) for rel, data in sorted(committed.items()) if rel.startswith("source/") and keep_source(rel)]
    if "source/build_all.py" not in dict(entries):
        raise ReleaseError("source/build_all.py is not committed")
    entries.append(("plugin/" + DLL, dll_bytes))
    for name, rel in PACKAGE_FILES:
        if rel not in committed:
            raise ReleaseError("%s is not committed (package entry %s)" % (rel, name))
        entries.append((name, committed[rel]))
    return entries


def make_zip(entries):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for name, data in entries:
            info = zipfile.ZipInfo(name, ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            info.create_system = 0
            z.writestr(info, data)
    return buf.getvalue()


def lint_files(paths, private, allow):
    problems = []
    for p in paths:
        problems += lint.scan_file(p, private, allow)
    return problems


def license_holder(text):
    m = LICENSE_RE.search(text)
    if not m:
        raise ReleaseError("LICENSE has no 'Copyright (c) YEAR NAME' line")
    return m.group(2)


def set_owner(root, owner):
    """Puts owner into LICENSE's copyright line and owner/REPO_NAME into AppInfo.ManifestUrl; returns the files it
    changed."""
    changed = []
    lic = root / "LICENSE"
    text = lic.read_bytes().decode("utf-8")          # bytes in and out: line endings stay as they are
    if license_holder(text) != owner:
        lic.write_bytes(LICENSE_RE.sub(lambda x: x.group(1) + owner + x.group(3), text, count=1).encode("utf-8"))
        changed.append("LICENSE")
    app_cs = root / "installer" / "src" / "AppInfo.cs"
    text = app_cs.read_bytes().decode("utf-8")
    m = MANIFEST_URL_RE.search(text)
    if not m:
        raise ReleaseError("no ManifestUrl in %s" % app_cs)
    if m.group(2) != owner + "/" + REPO_NAME:
        app_cs.write_bytes(MANIFEST_URL_RE.sub(lambda x: x.group(1) + owner + "/" + REPO_NAME + x.group(3), text, count=1)
                           .encode("utf-8"))
        changed.append("installer/src/AppInfo.cs")
    return changed


def build_app(root):
    cmd = root / "installer" / "build.cmd"
    r = subprocess.run(["cmd", "/c", str(cmd)], cwd=str(cmd.parent), capture_output=True, text=True)
    if r.returncode != 0:
        raise ReleaseError("installer/build.cmd failed (exit %d):\n%s%s" % (r.returncode, r.stdout, r.stderr))


def check_app(exe_bytes, owner, app_cs):
    if not exe_bytes.startswith(b"MZ"):
        raise ReleaseError("%s is not an exe" % EXE)
    if manifest_url(owner).encode("utf-16-le") not in exe_bytes:
        raise ReleaseError("%s does not read %s; rebuild it (installer/build.cmd) after setting the owner in %s"
                           % (EXE, manifest_url(owner), app_cs))


def check_plugin(dll_bytes):
    if not dll_bytes.startswith(b"MZ") or PLUGIN_MARKER not in dll_bytes:
        raise ReleaseError("plugin/%s is not the Pikes Peak plugin" % DLL)


def check_reference(ref):
    for k in ("stage_sha256", "frontend_sha256", "gravel_sha256"):
        if not SHA_RE.match(str(ref.get(k, ""))):
            raise ReleaseError("release/reference.json: %s is not a SHA-256" % k)
    exes = ref.get("dr2_exe_sha256")
    if not exes or not all(SHA_RE.match(str(h)) and h != ZERO for h in exes):
        raise ReleaseError("release/reference.json: dr2_exe_sha256 must list the supported dirtrally2.exe hashes")
    for k in ("seconds", "minutes", "peak_bytes", "output_bytes"):
        if not isinstance(ref.get(k), int) or ref[k] <= 0:
            raise ReleaseError("release/reference.json: %s must be a positive whole number" % k)
    if ref["minutes"] * 60 < ref["seconds"]:
        raise ReleaseError("release/reference.json: minutes (a slower PC's time) is below the accepted build's seconds")


def make_manifest(old, version, owner, app_version, zip_bytes, unpacked, exe_bytes, dll_bytes, ref, runtime):
    plugins = [h.upper() for h in old.get("plugin_sha256", []) if SHA_RE.match(h.upper()) and h != ZERO]
    if sha256(dll_bytes) not in plugins:
        plugins.append(sha256(dll_bytes))
    return {
        "schema": 1,
        "app": {
            "version": app_version,
            "url": download_url(owner, version, EXE),
            "sha256": sha256(exe_bytes),
        },
        "mod": {
            "version": version,
            "package_url": download_url(owner, version, "pikes-peak-%s.zip" % version),
            "package_sha256": sha256(zip_bytes),
            "stage_sha256": ref["stage_sha256"],
            "frontend_sha256": ref["frontend_sha256"],
            "gravel_sha256": ref["gravel_sha256"],       # the gravel road-look overlay (installer 1.1.0 checks it)
            "disk_bytes": ref["peak_bytes"] + ref["output_bytes"] + unpacked,
            "minutes": ref["minutes"],   # a slower PC's time; the app quotes it as "up to about"
        },
        "python": runtime,
        "dr2": {"app_id": DR2_APP_ID, "exe_sha256": list(ref["dr2_exe_sha256"])},
        "dr1": {"app_id": DR1_APP_ID},
        "plugin_sha256": plugins,
    }


def release(version, owner, root, build=True):
    """Returns (zip path, zip bytes, manifest dict). Raises ReleaseError, writing nothing to dist or the manifest."""
    if not VERSION_RE.match(version):
        raise ReleaseError("VERSION must look like 1.0.0, not %r" % version)
    if not OWNER_RE.match(owner):
        raise ReleaseError("--owner must be a GitHub account name, not %r" % owner)
    root = pathlib.Path(root).resolve()
    # 0. the privacy gate fails closed
    private = lint.load_private(root / PRIVATE_NAME)
    if not private:
        raise ReleaseError("%s is missing or empty: the lint needs the owner's private strings (one per line)"
                           % (root / PRIVATE_NAME))
    allow = lint.load_allow()

    # 1. the owner's name in LICENSE and the app; the release is made only from committed files
    changed = set_owner(root, owner)
    if changed:
        raise ReleaseError("%s now name %s: commit them, then run this again" % (" and ".join(changed), owner))
    dirty = uncommitted(root)
    if dirty:
        raise ReleaseError("uncommitted changes in files the release is made from (commit them first): "
                           + ", ".join(dirty))
    committed = committed_files(root)
    holder = license_holder(committed.get("LICENSE", b"").decode("utf-8", "replace"))
    if holder != owner:
        raise ReleaseError("the committed LICENSE names %r, not the owner %r" % (holder, owner))

    # 2. the repository and every package input must pass the lint before anything is written
    dll_path = root / "plugin" / DLL
    if not dll_path.is_file():
        raise ReleaseError("%s is missing" % dll_path)
    dll_bytes = dll_path.read_bytes()
    entries = package_entries(root, committed, dll_bytes)
    problems = lint_files([root / n for n in git_files(root)], private, allow)
    problems += lint.scan_file(dll_path, private, allow)
    for name, data in entries:
        problems += lint.scan_bytes("package:" + name, data, private, allow)
    if problems:
        raise ReleaseError("\n".join("LINT: " + p for p in problems))

    ref = read_json(root / "release" / "reference.json")
    check_reference(ref)
    runtime = read_json(root / "release" / "runtime.json")
    if not isinstance(runtime, list) or not runtime:
        raise ReleaseError("release/runtime.json lists no Python files")
    manifest_path = root / "manifest.json"
    old = read_json(manifest_path)
    check_plugin(dll_bytes)

    # 3. the app reads the manifest of this owner's repository
    app_cs = root / "installer" / "src" / "AppInfo.cs"
    m = APP_VERSION_RE.search(app_cs.read_text(encoding="utf-8"))
    if not m:
        raise ReleaseError("no Version in %s" % app_cs)
    app_version = m.group(1)
    exe_path = root / "installer" / "bin" / EXE
    if build:
        build_app(root)
    if not exe_path.is_file():
        raise ReleaseError("%s is missing; run installer/build.cmd" % exe_path)
    exe_bytes = exe_path.read_bytes()
    check_app(exe_bytes, owner, app_cs)
    problems = lint.scan_file(exe_path, private, allow)
    if problems:
        raise ReleaseError("\n".join("LINT: " + p for p in problems))

    # 4. the package and the manifest, in memory
    zip_bytes = make_zip(entries)
    unpacked = sum(len(data) for _, data in entries)
    manifest = make_manifest(old, version, owner, app_version, zip_bytes, unpacked, exe_bytes, dll_bytes, ref,
                             runtime)
    text = json.dumps(manifest, indent=2) + "\n"
    problems = lint.scan_text("manifest.json", text, private, allow)
    if problems:
        raise ReleaseError("\n".join("LINT: " + p for p in problems))

    # 5. write
    dist = root / "dist"
    dist.mkdir(exist_ok=True)
    zip_path = dist / ("pikes-peak-%s.zip" % version)
    zip_path.write_bytes(zip_bytes)
    (dist / EXE).write_bytes(exe_bytes)
    manifest_path.write_bytes(text.encode("utf-8"))
    return zip_path, zip_bytes, manifest


def main(argv):
    ap = argparse.ArgumentParser(prog="make_release.py", description=__doc__.splitlines()[0])
    ap.add_argument("version")
    ap.add_argument("--owner", default="owner")
    ap.add_argument("--root", default=str(HERE.parent))
    ap.add_argument("--no-build", action="store_true")
    a = ap.parse_args(argv)
    try:
        zip_path, zip_bytes, manifest = release(a.version, a.owner, a.root, build=not a.no_build)
    except ReleaseError as e:
        print(str(e))
        print("make_release: refused, nothing written")
        return 1
    mod = manifest["mod"]
    print("%s  %d bytes  SHA-256 %s" % (zip_path, len(zip_bytes), mod["package_sha256"]))
    print("%s  SHA-256 %s" % (zip_path.parent / EXE, manifest["app"]["sha256"]))
    print("manifest.json: mod %s, app %s, disk_bytes %d, minutes %d, plugins %d"
          % (mod["version"], manifest["app"]["version"], mod["disk_bytes"], mod["minutes"],
             len(manifest["plugin_sha256"])))
    for line in next_steps(a.version, a.owner):
        print(line)
    return 0


def next_steps(version, owner):
    """What to run after a release is built: the tag comes from here, never typed by hand."""
    tag = "v" + version
    return ["",
            "Next (the tag comes from here; do not type it by hand):",
            "  1. git push    (the release's commits, without manifest.json)",
            "  2. gh release create %s dist/pikes-peak-%s.zip dist/%s --repo %s/%s --title %s"
            % (tag, version, EXE, owner, REPO_NAME, tag),
            "  3. python release/check_release.py",
            "  4. commit manifest.json and git push    (the pre-push hook runs the same check)"]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
