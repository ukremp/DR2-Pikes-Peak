r"""Checks that a manifest's release files are on GitHub, before the manifest is pushed.

Usage: python release/check_release.py [--manifest PATH] [--rev REV]

Reads manifest.json (the working tree's, PATH, or the one committed in REV), then for the app and the package:
- the URL must be .../releases/download/v<mod version>/<file> (not another tag, not /latest/);
- the file must download, and its SHA-256 must be the manifest's.

Run it after uploading both files to the GitHub release and before pushing manifest.json: installers read the manifest
from main at once, so a manifest whose files are missing makes every install and update fail. The pre-push hook
(.githooks/pre-push) runs it whenever a push to main changes manifest.json. Exit code 0 when everything matches.
"""
import argparse
import hashlib
import json
import pathlib
import re
import subprocess
import sys
import urllib.error
import urllib.request

HERE = pathlib.Path(__file__).resolve().parent
URL_RE = re.compile(r"^https://github\.com/[^/]+/[^/]+/releases/download/([^/]+)/([^/]+)$")
SHA_RE = re.compile(r"^[0-9A-F]{64}$")
TIMEOUT = 60


class FetchError(Exception):
    pass


def fetch(url):
    """The bytes at url (redirects followed), or FetchError."""
    req = urllib.request.Request(url, headers={"User-Agent": "pikes-peak-release-check"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.read()
    except (urllib.error.URLError, OSError) as e:
        raise FetchError(str(e))


def field(manifest, path):
    node = manifest
    for k in path.split("."):
        if not isinstance(node, dict) or k not in node:
            return None
        node = node[k]
    return node if isinstance(node, str) else None


def check(manifest, fetch=fetch):
    """Problems (strings) with the manifest's app and package downloads; [] when both are published and match."""
    version = field(manifest, "mod.version")
    if not version:
        return ["manifest has no mod.version"]
    tag = "v" + version
    items = [("app", "app.url", "app.sha256"), ("package", "mod.package_url", "mod.package_sha256")]
    problems = []
    for what, url_key, sha_key in items:
        url, want = field(manifest, url_key), (field(manifest, sha_key) or "").upper()
        if not url or not SHA_RE.match(want):
            problems.append("manifest has no %s or no valid %s" % (url_key, sha_key))
            continue
        m = URL_RE.match(url)
        if not m or m.group(1) != tag:
            problems.append("%s %s is not on the release tag %s (expected .../releases/download/%s/<file>)"
                            % (what, url, tag, tag))
            continue
        try:
            data = fetch(url)
        except FetchError as e:
            problems.append("%s %s: %s. Is the GitHub release tagged exactly %s, with %s uploaded?"
                            % (what, url, e, tag, m.group(2)))
            continue
        got = hashlib.sha256(data).hexdigest().upper()
        if got != want:
            problems.append("%s %s: SHA-256 %s, the manifest says %s. Upload the files make_release wrote to dist/"
                            % (what, url, got, want))
    return problems


def load(path=None, rev=None):
    if rev:
        try:
            text = subprocess.run(["git", "show", "%s:manifest.json" % rev], cwd=str(HERE.parent),
                                  capture_output=True, check=True).stdout.decode("utf-8")
        except (OSError, subprocess.CalledProcessError) as e:
            raise ValueError("cannot read manifest.json at %s: %s" % (rev, e))
    else:
        p = pathlib.Path(path) if path else HERE.parent / "manifest.json"
        text = p.read_text(encoding="utf-8")
    return json.loads(text)


def main(argv, fetch=fetch):
    ap = argparse.ArgumentParser(prog="check_release.py", description=__doc__.splitlines()[0])
    ap.add_argument("--manifest")
    ap.add_argument("--rev")
    a = ap.parse_args(argv)
    try:
        manifest = load(a.manifest, a.rev)
    except (OSError, ValueError) as e:
        print("check_release: %s" % e)
        return 1
    problems = check(manifest, fetch)
    for p in problems:
        print("check_release: " + p)
    if problems:
        print("check_release: do not push this manifest.json yet")
        return 1
    print("check_release: ok, mod %s and app %s are published and match the manifest"
          % (manifest["mod"]["version"], manifest["app"]["version"]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
