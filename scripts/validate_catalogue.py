#!/usr/bin/env python3
"""Validate catalogue.json (stdlib only).

Enforces the same rules the openCatalog plugin applies when it parses the
catalogue (C1-C3 in its DESIGN.md), but where the plugin silently drops a
bad entry this script fails. It must stay at least as strict as the plugin:
anything that passes here must survive the plugin's parser unchanged.
Optionally downloads wheels and checks them.

Every regex is applied with fullmatch: "$" alone would accept a trailing "\\n".
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import re
import subprocess
import sys
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
OWN_ID = "opencatalog"
OWN_REPOSITORY = "zfouts/openhop-opencatalog-plugin"
# The plugin repos are moving to github.com/texasmesh. openCatalog 1.2.1+ accepts its own entry
# from either; older openCatalogs only from zfouts/, so the catalogue keeps zfouts/ (GitHub
# redirects it) until those have updated. The zfouts/ name is retired in a later release.
OWN_REPOSITORIES = (OWN_REPOSITORY, "texasmesh/openhop-opencatalog-plugin")
MAX_CATALOGUE_BYTES = 4 * 1024 * 1024  # the plugin's fetch cap
MAX_WHEEL_BYTES = 100 * 1024 * 1024
MAX_MEMBERS = 10_000
MAX_MANIFEST_BYTES = 64 * 1024
DOWNLOAD_TIMEOUT = 120

ID_RE = re.compile(r"[a-z0-9][a-z0-9._-]*")
REPO_RE = re.compile(r"[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+")
DIST_RE = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9._-]*[A-Za-z0-9])?")  # PEP 508 name
REV_RE = re.compile(r"[a-f0-9]{40}")
SHA_RE = re.compile(r"[a-f0-9]{64}")
_NUM = r"(0|[1-9][0-9]*)"
MIN_VER_RE = re.compile(rf"{_NUM}\.{_NUM}\.{_NUM}")
VERSION_RE = re.compile(
    rf"{_NUM}\.{_NUM}\.{_NUM}(?:-(?:[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?"
)
# PEP 440 (packaging's VERSION_PATTERN): the plugin parses version with
# packaging.version.Version, so a semver suffix it rejects ("-foo") must fail here.
PEP440_RE = re.compile(r"""
    v?
    (?:(?:[0-9]+)!)?
    (?:[0-9]+(?:\.[0-9]+)*)
    (?:[-_\.]?(?:alpha|a|beta|b|preview|pre|c|rc)[-_\.]?(?:[0-9]+)?)?
    (?:(?:-(?:[0-9]+))|(?:[-_\.]?(?:post|rev|r)[-_\.]?(?:[0-9]+)?))?
    (?:[-_\.]?(?:dev)[-_\.]?(?:[0-9]+)?)?
    (?:\+(?:[a-z0-9]+(?:[-_\.][a-z0-9]+)*))?
""", re.VERBOSE | re.IGNORECASE)
FILENAME_RE = re.compile(r"[A-Za-z0-9_.+-]+\.whl")
TAG_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]*")  # wheel_url release tag segment

REQUIRED = ("id", "name", "description", "repository", "version", "wheel_url", "sha256")
OPTIONAL = (
    "category", "logo", "homepage", "tags", "distribution",
    "source_revision", "min_repeater_version",
)
# field -> (min length, max length)
STR_LIMITS = {
    "id": (1, 64), "name": (1, 64), "description": (0, 2000), "repository": (1, 100),
    "category": (1, 32), "logo": (1, 500), "homepage": (1, 500),
    "wheel_url": (1, 500), "version": (1, 64), "distribution": (1, 100),
}
MAX_TAGS = 16
MAX_TAG_LEN = 32


def _has_control(value: str, multiline: bool = False) -> bool:
    allowed = "\n\r\t" if multiline else ""
    return any((ord(c) < 32 or ord(c) == 127) and c not in allowed for c in value)


def _https_url_ok(value: str) -> bool:
    """The plugin's logo/homepage rule: https, a host, no userinfo or whitespace."""
    if any(c.isspace() for c in value):
        return False
    try:
        parts = urlsplit(value)
        parts.port
    except ValueError:
        return False
    return parts.scheme == "https" and bool(parts.hostname) and "@" not in parts.netloc


def _entry_errors(entry: object) -> list[str]:
    """Rule violations for one entry (excluding cross-entry uniqueness)."""
    if not isinstance(entry, dict):
        return ["entry is not an object"]
    errs: list[str] = []
    for key in sorted(set(entry) - set(REQUIRED) - set(OPTIONAL)):
        errs.append(f"unknown field {key!r}")
    for key in REQUIRED:
        if key not in entry:
            errs.append(f"missing required field {key!r}")
    for key, value in entry.items():
        if key not in REQUIRED and key not in OPTIONAL:
            continue
        if key == "tags":
            if not isinstance(value, list):
                errs.append("tags must be a list")
                continue
            if len(value) > MAX_TAGS:
                errs.append(f"tags has more than {MAX_TAGS} items")
            for tag in value:
                if not isinstance(tag, str) or not 1 <= len(tag) <= MAX_TAG_LEN:
                    errs.append(f"each tag must be a string of 1-{MAX_TAG_LEN} chars")
                    break
                if tag != tag.strip() or _has_control(tag):
                    errs.append("tags must not have surrounding whitespace or control characters")
                    break
            if all(isinstance(t, str) for t in value) and len(set(value)) != len(value):
                errs.append("tags must be unique")
            continue
        if not isinstance(value, str):
            errs.append(f"{key} must be a string")
            continue
        if key in STR_LIMITS:
            lo, hi = STR_LIMITS[key]
            if not lo <= len(value) <= hi:
                errs.append(f"{key} must be {lo}-{hi} characters (got {len(value)})")
        # The plugin strips strings; require them already stripped so what CI
        # checked is exactly what the plugin keeps.
        if value != value.strip():
            errs.append(f"{key} must not have leading or trailing whitespace")
        if _has_control(value, multiline=key == "description"):
            errs.append(f"{key} contains control characters")
        patterns = {
            "id": ID_RE, "repository": REPO_RE, "distribution": DIST_RE,
            "source_revision": REV_RE, "sha256": SHA_RE,
            "min_repeater_version": MIN_VER_RE, "version": VERSION_RE,
        }
        if key in patterns and not patterns[key].fullmatch(value):
            errs.append(f"{key} has an invalid format: {value!r}")
        elif key == "version" and not PEP440_RE.fullmatch(value):
            errs.append(f"version is not a valid PEP 440 version: {value!r}")
        if key == "repository" and set(value.split("/")) & {".", ".."}:
            errs.append(f"repository has an invalid format: {value!r}")
        if key in ("logo", "homepage") and not _https_url_ok(value):
            errs.append(f"{key} must be an https:// URL")
    if isinstance(entry.get("wheel_url"), str) and isinstance(entry.get("repository"), str) \
            and isinstance(entry.get("version"), str):
        err = _wheel_url_error(entry["wheel_url"], entry["repository"], entry["version"])
        if err:
            errs.append(err)
    if entry.get("id") == OWN_ID and entry.get("repository") not in OWN_REPOSITORIES:
        errs.append(f"the {OWN_ID!r} entry must have repository "
                    + " or ".join(repr(r) for r in OWN_REPOSITORIES))
    return errs


def _wheel_url_error(url: str, repository: str, version: str) -> str | None:
    """Mirror of openHop's approved-wheel-URL rule (stricter: no %-escapes)."""
    prefix = "wheel_url: "
    # Before urlsplit, which silently drops tab, CR and LF.
    if any(c.isspace() or ord(c) < 32 or ord(c) == 127 for c in url):
        return prefix + "must not contain whitespace or control characters"
    try:
        parts = urlsplit(url)
    except ValueError:
        return prefix + "not a valid URL"
    if parts.scheme != "https" or parts.netloc != "github.com":
        return prefix + "must be an https://github.com release URL"
    if parts.query or parts.fragment or ";" in parts.path or "?" in url or "#" in url:
        return prefix + "must not contain params, a query or a fragment"
    if "%" in parts.path or "\\" in parts.path:
        return prefix + "must not contain escapes or backslashes"
    segs = parts.path.split("/")
    # ['', owner, repo, 'releases', 'download', tag, file]
    if len(segs) != 7 or segs[0] != "" or segs[3:5] != ["releases", "download"]:
        return prefix + "path must be /<repository>/releases/download/<tag>/<file>.whl"
    if f"{segs[1]}/{segs[2]}" != repository:
        return prefix + f"must point at a release asset of {repository}"
    if not TAG_RE.fullmatch(segs[5]):
        return prefix + "invalid release tag (must match [A-Za-z0-9][A-Za-z0-9._+-]*)"
    if not FILENAME_RE.fullmatch(segs[6]):
        return prefix + "file name must match [A-Za-z0-9_.+-]+.whl"
    if f"-{version}-" not in segs[6]:
        return prefix + f"file name must contain -{version}-"
    return None


def validate_data(data: object) -> list[str]:
    """All problems in a parsed catalogue, empty when valid."""
    if not isinstance(data, dict):
        return ["catalogue must be a JSON object"]
    errs: list[str] = []
    for key in sorted(set(data) - {"schema", "plugins"}):
        errs.append(f"unknown top-level field {key!r}")
    schema = data.get("schema")
    if type(schema) is not int or schema != 2:
        errs.append(f"schema must be the integer 2 (got {schema!r})")
    plugins = data.get("plugins")
    if not isinstance(plugins, list):
        errs.append("plugins must be a list")
        return errs
    # repository and wheel_url compare case-insensitively, as in the plugin
    # (GitHub owner/repo is case-insensitive): "ZFOUTS/x" duplicates "zfouts/x".
    seen: dict[str, dict[str, int]] = {"id": {}, "repository": {}, "wheel_url": {}}
    ids: list[str] = []
    for i, entry in enumerate(plugins):
        label = f"plugins[{i}]"
        if isinstance(entry, dict) and isinstance(entry.get("id"), str):
            label += f" ({entry['id']})"
        for msg in _entry_errors(entry):
            errs.append(f"{label}: {msg}")
        if not isinstance(entry, dict):
            continue
        for field, table in seen.items():
            value = entry.get(field)
            if isinstance(value, str):
                key = value if field == "id" else value.lower()
                if key in table:
                    errs.append(f"{label}: duplicate {field} {value!r} (also plugins[{table[key]}])")
                else:
                    table[key] = i
        if isinstance(entry.get("id"), str):
            ids.append(entry["id"])
    if ids != sorted(ids):
        errs.append("plugins must be sorted by id")
    return errs


def load_catalogue(path: Path) -> tuple[object, list[str]]:
    try:
        raw = path.read_bytes()
        if len(raw) > MAX_CATALOGUE_BYTES:
            return None, [f"{path} is larger than {MAX_CATALOGUE_BYTES} bytes"]
        text = raw.decode("utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        return None, [f"cannot read {path}: {exc}"]
    try:
        return json.loads(text), []
    except json.JSONDecodeError as exc:
        return None, [f"{path} is not valid JSON: {exc}"]


# ---------------------------------------------------------------- wheels

def _open_url(url: str):
    return urllib.request.urlopen(url, timeout=DOWNLOAD_TIMEOUT)  # noqa: S310 (https checked)


def download_wheel(url: str, opener=None) -> bytes:
    opener = opener or _open_url
    if not url.startswith("https://"):
        raise ValueError("wheel_url is not HTTPS")
    with opener(url) as resp:
        length = resp.headers.get("Content-Length") if getattr(resp, "headers", None) else None
        if length and length.isdigit() and int(length) > MAX_WHEEL_BYTES:
            raise ValueError(f"wheel larger than {MAX_WHEEL_BYTES} bytes")
        buf = bytearray()
        while True:
            chunk = resp.read(1024 * 1024)
            if not chunk:
                break
            buf += chunk
            if len(buf) > MAX_WHEEL_BYTES:
                raise ValueError(f"wheel larger than {MAX_WHEEL_BYTES} bytes")
    return bytes(buf)


def check_wheel_bytes(entry: dict, blob: bytes) -> list[str]:
    errs: list[str] = []
    if hashlib.sha256(blob).hexdigest() != entry["sha256"]:
        errs.append(f"sha256 mismatch (actual {hashlib.sha256(blob).hexdigest()})")
        return errs
    try:
        zf = zipfile.ZipFile(io.BytesIO(blob))
    except zipfile.BadZipFile:
        return ["wheel is not a valid zip file"]
    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_MEMBERS:
            return [f"wheel has more than {MAX_MEMBERS} members"]
        names = [i.filename for i in infos]
        if len(set(names)) != len(names):
            return ["wheel has duplicate member names"]
        for n in names:
            if n.startswith("/") or "\\" in n or ".." in n.split("/"):
                return [f"unsafe member name {n!r}"]
        manifests = [i for i in infos if i.filename.endswith("openhop-plugin.json")]
        pat = re.compile(
            r"[^/]+\.data/data/share/openhop/plugins/"
            + re.escape(entry["id"]) + r"/openhop-plugin\.json"
        )
        if len(manifests) != 1 or not pat.fullmatch(manifests[0].filename):
            return [
                "wheel must contain exactly one openhop-plugin.json, at "
                f"<name>.data/data/share/openhop/plugins/{entry['id']}/openhop-plugin.json "
                f"(found {[m.filename for m in manifests]})"
            ]
        info = manifests[0]
        if info.file_size > MAX_MANIFEST_BYTES:
            return ["manifest is larger than 64 KiB"]
        try:
            manifest = json.loads(zf.read(info).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return ["manifest is not valid JSON"]
    if not isinstance(manifest, dict):
        return ["manifest is not a JSON object"]
    for key in ("id", "version"):
        if manifest.get(key) != entry[key]:
            errs.append(f"manifest {key} {manifest.get(key)!r} != entry {key} {entry[key]!r}")
    return errs


def check_wheels(entries: list[dict], opener=None) -> list[str]:
    errs: list[str] = []
    for entry in entries:
        try:
            blob = download_wheel(entry["wheel_url"], opener)
        except Exception as exc:  # network, size, scheme
            errs.append(f"{entry['id']}: cannot download wheel: {exc}")
            continue
        for msg in check_wheel_bytes(entry, blob):
            errs.append(f"{entry['id']}: {msg}")
    return errs


def _changed_vs(entries: list[dict], baseline: object) -> list[dict]:
    """Entries new or different relative to a parsed baseline catalogue.
    An unusable baseline means everything is checked."""
    try:
        old = {p["id"]: p for p in baseline["plugins"]}
    except (KeyError, TypeError):
        return list(entries)
    return [e for e in entries if old.get(e["id"]) != e]


def changed_entries(entries: list[dict], ref: str, path: Path) -> list[dict]:
    """Entries that are new or different relative to catalogue.json at `ref`."""
    rel = path.resolve().relative_to(ROOT).as_posix()
    proc = subprocess.run(
        ["git", "show", f"{ref}:{rel}"], cwd=ROOT, capture_output=True, text=True,
    )
    if proc.returncode != 0:
        return list(entries)  # no baseline: check everything
    try:
        return _changed_vs(entries, json.loads(proc.stdout))
    except ValueError:
        return list(entries)


def changed_entries_vs_file(entries: list[dict], baseline: Path) -> list[dict]:
    """Entries that are new or different relative to the catalogue file `baseline`."""
    data, errs = load_catalogue(baseline)
    if errs:
        return list(entries)  # no baseline: check everything
    return _changed_vs(entries, data)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--catalogue", type=Path, default=ROOT / "catalogue.json")
    ap.add_argument("--check-wheels", nargs="*", metavar="ID",
                    help="also download and verify wheels (all entries, or the named ids)")
    since = ap.add_mutually_exclusive_group()
    since.add_argument("--changed-since", metavar="REF",
                       help="with --check-wheels: only entries added/changed vs catalogue.json at git REF")
    since.add_argument("--baseline", type=Path, metavar="PATH",
                       help="with --check-wheels: only entries added/changed vs the catalogue file PATH")
    args = ap.parse_args(argv)

    data, errs = load_catalogue(args.catalogue)
    if not errs:
        errs = validate_data(data)
    if errs:
        for e in errs:
            print(f"ERROR: {e}", file=sys.stderr)
        return 1
    entries = data["plugins"]
    print(f"OK: {len(entries)} plugin(s): " + ", ".join(f"{e['id']}@{e['version']}" for e in entries))

    if args.check_wheels is not None:
        selected = entries
        if args.check_wheels:
            unknown = set(args.check_wheels) - {e["id"] for e in entries}
            if unknown:
                print(f"ERROR: unknown plugin id(s): {sorted(unknown)}", file=sys.stderr)
                return 1
            selected = [e for e in entries if e["id"] in args.check_wheels]
        if args.changed_since:
            selected = changed_entries(selected, args.changed_since, args.catalogue)
        elif args.baseline:
            selected = changed_entries_vs_file(selected, args.baseline)
        errs = check_wheels(selected)
        if errs:
            for e in errs:
                print(f"ERROR: {e}", file=sys.stderr)
            return 1
        print(f"OK: verified {len(selected)} wheel(s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
