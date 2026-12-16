import copy
import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import validate_catalogue as vc  # noqa: E402

# A frozen, known-good entry (OpenBot 2.1.0). Tests must not depend on the live
# catalogue.json, or every version bump in a catalogue PR breaks them.
REAL = {
    "id": "openhop.openbot",
    "name": "OpenBot",
    "description": "Standalone MeshCore command bot: !path, !seen, !wx and your own commands, scoped by channel and region, with optional CoreScope map links and !mpath.",
    "repository": "zfouts/openhop-openbot-plugin",
    "category": "automation",
    "logo": "https://raw.githubusercontent.com/zfouts/openhop-openbot-plugin/main/assets/icon.png",
    "distribution": "openhop-openbot-plugin",
    "source_revision": "52e775488b6be2a0d634a023d65baa3045a1d85c",
    "version": "2.1.0",
    "wheel_url": "https://github.com/zfouts/openhop-openbot-plugin/releases/download/v2.1.0/openhop_openbot_plugin-2.1.0-py3-none-any.whl",
    "sha256": "c5718b580c2d0de8179d09c79413ccdffb581a08a533083394ede273dca72438",
    "min_repeater_version": "1.1.4",
    "homepage": "https://github.com/zfouts/openhop-openbot-plugin",
    "tags": [
        "bot",
        "commands",
        "path",
        "weather",
        "meshcore",
        "companion"
    ]
}


def entry(**kw):
    e = copy.deepcopy(REAL)
    e.update(kw)
    return e


def cat(*plugins):
    return {"schema": 2, "plugins": list(plugins)}


def test_real_catalogue_valid():
    assert vc.validate_data(json.loads((ROOT / "catalogue.json").read_text())) == []


def test_schema_file_matches_required_fields():
    schema = json.loads((ROOT / "schema" / "catalogue.schema.json").read_text())
    item = schema["properties"]["plugins"]["items"]
    assert item["additionalProperties"] is False
    assert set(item["required"]) == set(vc.REQUIRED)
    assert set(item["properties"]) == set(vc.REQUIRED) | set(vc.OPTIONAL)


def has(errs, text):
    return any(text in e for e in errs)


@pytest.mark.parametrize("data,text", [
    ([], "must be a JSON object"),
    ({"schema": 1, "plugins": []}, "schema must be"),
    ({"schema": True, "plugins": []}, "schema must be"),
    ({"schema": 2, "plugins": {}}, "plugins must be a list"),
    ({"schema": 2, "plugins": [], "x": 1}, "unknown top-level"),
    (cat("nope"), "not an object"),
])
def test_top_level_failures(data, text):
    assert has(vc.validate_data(data), text)


@pytest.mark.parametrize("kw,text", [
    ({"id": "Bad_ID"}, "id has an invalid format"),
    ({"id": "-x"}, "id has an invalid format"),
    ({"name": ""}, "name must be"),
    ({"name": "x" * 65}, "name must be"),
    ({"description": "x" * 2001}, "description must be"),
    ({"category": "x" * 33}, "category must be"),
    ({"repository": "nope"}, "repository has an invalid format"),
    ({"repository": "a/" + "b" * 100}, "repository must be"),
    ({"logo": "http://x/y.png"}, "logo must be an https"),
    ({"homepage": "https://x/" + "a" * 500}, "homepage must be"),
    ({"tags": "bot"}, "tags must be a list"),
    ({"tags": ["a"] * 2}, "tags must be unique"),
    ({"tags": [str(i) for i in range(17)]}, "more than 16"),
    ({"tags": ["x" * 33]}, "each tag"),
    ({"tags": [1]}, "each tag"),
    ({"source_revision": "abc"}, "source_revision has an invalid"),
    ({"min_repeater_version": "1.1"}, "min_repeater_version has an invalid"),
    ({"version": "v2.1.0"}, "version has an invalid"),
    ({"version": 2}, "version must be a string"),
    ({"sha256": "A" * 64}, "sha256 has an invalid"),
    ({"sha256": "a" * 63}, "sha256 has an invalid"),
    ({"extra": "x"}, "unknown field"),
])
def test_entry_failures(kw, text):
    assert has(vc.validate_data(cat(entry(**kw))), text)


@pytest.mark.parametrize("field", vc.REQUIRED)
def test_missing_required(field):
    e = entry()
    del e[field]
    assert has(vc.validate_data(cat(e)), f"missing required field {field!r}")


@pytest.mark.parametrize("url,text", [
    ("http://github.com/zfouts/openhop-openbot-plugin/releases/download/v2.1.0/x-2.1.0-py3-none-any.whl", "github.com release"),
    ("https://evil.com/zfouts/openhop-openbot-plugin/releases/download/v2.1.0/x-2.1.0-py3-none-any.whl", "github.com release"),
    ("https://github.com/zfouts/openhop-openbot-plugin/releases/download/v2.1.0/x-2.1.0-py3-none-any.whl?a=1", "query"),
    ("https://github.com/zfouts/openhop-openbot-plugin/releases/download/v2.1.0/x-2.1.0-py3-none-any.whl#f", "fragment"),
    ("https://github.com/other/repo/releases/download/v2.1.0/x-2.1.0-py3-none-any.whl", "release asset of"),
    ("https://github.com/zfouts/openhop-openbot-plugin/archive/x-2.1.0-py3-none-any.whl", "path must be"),
    ("https://github.com/zfouts/openhop-openbot-plugin/releases/download/v2.1.0/x-9.9.9-py3-none-any.whl", "must contain -2.1.0-"),
    ("https://github.com/zfouts/openhop-openbot-plugin/releases/download/v2.1.0/x-2.1.0-py3-none-any.zip", "file name"),
    ("https://github.com/zfouts/openhop-openbot-plugin/releases/download/../x-2.1.0-py3-none-any.whl", "invalid release tag"),
    ("https://github.com/zfouts/openhop-openbot-plugin/releases/download/v2.1.0/x%2F-2.1.0-.whl", "escapes"),
])
def test_wheel_url_failures(url, text):
    assert has(vc.validate_data(cat(entry(wheel_url=url))), text)


OWNER_URL = "https://github.com/zfouts/openhop-openbot-plugin/releases/download/{}/x-2.1.0-py3-none-any.whl"


@pytest.mark.parametrize("tag", ["-v1", ".v1", "+v1", "_v1", "v1~", "v1:2", "v\u00e9", "v1=2", "v1!"])
def test_wheel_url_bad_tag(tag):
    assert has(vc.validate_data(cat(entry(wheel_url=OWNER_URL.format(tag)))), "invalid release tag")


@pytest.mark.parametrize("tag", ["v1\n", "v1\t", "v 1", "v1\x00"])
def test_wheel_url_whitespace_or_control_in_tag(tag):
    # urlsplit silently drops \t \r \n, so this must be caught before splitting.
    assert has(vc.validate_data(cat(entry(wheel_url=OWNER_URL.format(tag)))), "wheel_url: must not contain")


@pytest.mark.parametrize("tag", ["v2.1.0", "2.1.0", "v1.0.0-rc.1", "v1+build.5", "edge", "v1_2"])
def test_wheel_url_good_tag(tag):
    assert vc.validate_data(cat(entry(wheel_url=OWNER_URL.format(tag)))) == []


@pytest.mark.parametrize("field", [
    "id", "repository", "version", "sha256", "source_revision", "min_repeater_version",
    "distribution", "wheel_url",
])
def test_trailing_newline_rejected(field):
    # re.match with "$" accepts "x\n"; fullmatch must not.
    e = entry()
    e[field] = e[field] + "\n"
    assert vc.validate_data(cat(e)) != []


def test_trailing_newline_pattern_itself():
    for rx, value in [(vc.ID_RE, "a\n"), (vc.REPO_RE, "a/b\n"), (vc.SHA_RE, "a" * 64 + "\n"),
                      (vc.REV_RE, "a" * 40 + "\n"), (vc.FILENAME_RE, "a.whl\n"),
                      (vc.TAG_RE, "v1\n"), (vc.VERSION_RE, "1.0.0\n")]:
        assert rx.match(value) is None or rx.fullmatch(value) is None


@pytest.mark.parametrize("kw,text", [
    ({"id": "a" * 65}, "id must be"),
    ({"repository": "../x"}, "repository has an invalid format"),
    ({"repository": "x/."}, "repository has an invalid format"),
    ({"name": "Open\x00Bot"}, "control characters"),
    ({"name": " OpenBot"}, "whitespace"),
    ({"name": " "}, "whitespace"),
    ({"category": "auto\x7f"}, "control characters"),
    ({"description": "a\x1bb"}, "control characters"),
    ({"tags": [" bot"]}, "tags must not"),
    ({"description": "x\n"}, "whitespace"),
    ({"tags": ["b\x01"]}, "tags must not"),
    ({"distribution": "pkg."}, "distribution has an invalid"),
    ({"distribution": "x" * 101}, "distribution must be"),
    ({"logo": "https://user@x/y.png"}, "logo must be an https"),
    ({"logo": "https:///y.png"}, "logo must be an https"),
    ({"homepage": "https://x/a b"}, "homepage must be an https"),
    ({"homepage": "https://x:99999/"}, "homepage must be an https"),
])
def test_plugin_alignment_failures(kw, text):
    assert has(vc.validate_data(cat(entry(**kw))), text)


def test_description_may_be_multiline():
    assert vc.validate_data(cat(entry(description="line one\nline two\tok"))) == []


@pytest.mark.parametrize("version", ["2.1.0-foo", "2.1.0-alpha.beta"])
def test_semver_not_pep440_rejected(version):
    url = OWNER_URL.format("v" + version).replace("-2.1.0-", f"-{version}-")
    errs = vc.validate_data(cat(entry(version=version, wheel_url=url)))
    assert has(errs, "PEP 440"), errs


@pytest.mark.parametrize("version", ["2.1.0-rc.1", "2.1.0-beta", "2.1.0+edge.5"])
def test_semver_and_pep440_accepted(version):
    url = OWNER_URL.format("v" + version).replace("-2.1.0-", f"-{version}-")
    assert vc.validate_data(cat(entry(version=version, wheel_url=url))) == []


def test_duplicate_repository_case_insensitive():
    # ZFOUTS/... passes the format check, then the plugin drops the real entry
    # as a duplicate (it compares lowercased); CI must reject it.
    real = entry()
    impostor = entry(
        id="a.impostor",
        repository="ZFOUTS/openhop-openbot-plugin",
        wheel_url="https://github.com/ZFOUTS/openhop-openbot-plugin/releases/download/v9/y-2.1.0-py3-none-any.whl",
    )
    assert vc.validate_data(cat(impostor)) == []
    errs = vc.validate_data(cat(impostor, real))
    assert has(errs, "duplicate repository 'zfouts/openhop-openbot-plugin'")


def test_duplicate_wheel_url_case_insensitive():
    a = entry()
    b = entry(id="z.other", repository="x/other",
              wheel_url=a["wheel_url"].upper().replace("HTTPS://GITHUB.COM", "https://github.com"))
    errs = vc.validate_data(cat(a, b))
    assert has(errs, "duplicate wheel_url")


def test_catalogue_size_cap(tmp_path, monkeypatch):
    monkeypatch.setattr(vc, "MAX_CATALOGUE_BYTES", 10)
    p = write(tmp_path, cat(entry()))
    assert vc.main(["--catalogue", str(p)]) == 1


def test_duplicates_reported_together():
    a = entry()
    b = entry(id="openhop.other")
    errs = vc.validate_data(cat(a, b))
    assert has(errs, "duplicate repository") and has(errs, "duplicate wheel_url")
    assert has(vc.validate_data(cat(a, entry())), "duplicate id")


def test_not_sorted():
    a = entry(id="b.plugin", repository="x/b", wheel_url="https://github.com/x/b/releases/download/v1/b-2.1.0-py3-none-any.whl")
    b = entry(id="a.plugin", repository="x/a", wheel_url="https://github.com/x/a/releases/download/v1/a-2.1.0-py3-none-any.whl")
    assert has(vc.validate_data(cat(a, b)), "sorted by id")


def test_own_id_repository():
    url = "https://github.com/x/y/releases/download/v1/o-2.1.0-py3-none-any.whl"
    bad = entry(id="opencatalog", repository="x/y", wheel_url=url)
    assert has(vc.validate_data(cat(bad)), "must have repository")
    good = entry(id="opencatalog", repository=vc.OWN_REPOSITORY,
                 wheel_url=f"https://github.com/{vc.OWN_REPOSITORY}/releases/download/v1/o-2.1.0-py3-none-any.whl")
    assert vc.validate_data(cat(good)) == []


def test_multiple_errors_not_short_circuited():
    errs = vc.validate_data(cat(entry(name="", sha256="x", logo="http://a")))
    assert len(errs) >= 3


# ---------------------------------------------------------------- main/CLI

def write(tmp_path, data):
    p = tmp_path / "catalogue.json"
    p.write_text(json.dumps(data))
    return p


def test_main_ok_and_fail(tmp_path, capsys):
    assert vc.main(["--catalogue", str(write(tmp_path, cat(entry())))]) == 0
    assert vc.main(["--catalogue", str(write(tmp_path, cat(entry(name=""))))]) == 1
    assert "ERROR" in capsys.readouterr().err
    (tmp_path / "bad.json").write_text("{")
    assert vc.main(["--catalogue", str(tmp_path / "bad.json")]) == 1


# ---------------------------------------------------------------- wheels

def make_wheel(plugin_id="openhop.openbot", version="2.1.0", manifest_path=None, extra=()):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        path = manifest_path or f"p-{version}.data/data/share/openhop/plugins/{plugin_id}/openhop-plugin.json"
        z.writestr(path, json.dumps({"id": plugin_id, "version": version}))
        for name in extra:
            z.writestr(name, "x")
    return buf.getvalue()


class FakeResp:
    def __init__(self, blob, length=None):
        self._b = io.BytesIO(blob)
        self.headers = {"Content-Length": str(len(blob) if length is None else length)}

    def read(self, n=-1):
        return self._b.read(n)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def opener_for(blob, length=None):
    return lambda url: FakeResp(blob, length)


def wheel_entry(blob, **kw):
    return entry(sha256=hashlib.sha256(blob).hexdigest(), **kw)


def test_wheel_ok():
    blob = make_wheel()
    assert vc.check_wheels([wheel_entry(blob)], opener_for(blob)) == []


def test_wheel_sha_mismatch():
    blob = make_wheel()
    errs = vc.check_wheels([entry()], opener_for(blob))
    assert has(errs, "sha256 mismatch")


def test_wheel_wrong_manifest_id_and_version():
    blob = make_wheel(plugin_id="openhop.openbot", version="9.9.9")
    errs = vc.check_wheels([wheel_entry(blob)], opener_for(blob))
    assert has(errs, "manifest version")


def test_wheel_wrong_location():
    blob = make_wheel(manifest_path="openhop-plugin.json")
    assert has(vc.check_wheels([wheel_entry(blob)], opener_for(blob)), "exactly one")


def test_wheel_two_manifests():
    blob = make_wheel(extra=["q.data/data/share/openhop/plugins/other/openhop-plugin.json"])
    assert has(vc.check_wheels([wheel_entry(blob)], opener_for(blob)), "exactly one")


def test_wheel_not_zip():
    blob = b"not a zip"
    assert has(vc.check_wheels([wheel_entry(blob)], opener_for(blob)), "not a valid zip")


def test_wheel_too_large_header():
    blob = make_wheel()
    errs = vc.check_wheels([wheel_entry(blob)], opener_for(blob, length=vc.MAX_WHEEL_BYTES + 1))
    assert has(errs, "larger than")


def test_wheel_too_large_stream(monkeypatch):
    monkeypatch.setattr(vc, "MAX_WHEEL_BYTES", 10)
    blob = make_wheel()
    assert has(vc.check_wheels([wheel_entry(blob)], opener_for(blob, length=1)), "larger than")


def test_wheel_download_error():
    def boom(url):
        raise OSError("down")
    assert has(vc.check_wheels([entry()], boom), "cannot download")


def test_main_check_wheels_named_ids(tmp_path, monkeypatch):
    blob = make_wheel()
    p = write(tmp_path, cat(wheel_entry(blob)))
    monkeypatch.setattr(vc, "_open_url", opener_for(blob))
    assert vc.main(["--catalogue", str(p), "--check-wheels", "openhop.openbot"]) == 0
    assert vc.main(["--catalogue", str(p), "--check-wheels", "nope"]) == 1


def test_changed_entries(monkeypatch):
    old = {"schema": 2, "plugins": [entry(), entry(id="z.other")]}

    class P:
        returncode = 0
        stdout = json.dumps(old)

    monkeypatch.setattr(vc.subprocess, "run", lambda *a, **k: P())
    new_changed = entry(version="2.2.0")
    added = entry(id="zz.new")
    out = vc.changed_entries([new_changed, entry(id="z.other"), added], "origin/main", ROOT / "catalogue.json")
    assert [e["id"] for e in out] == ["openhop.openbot", "zz.new"]


def test_changed_entries_no_baseline(monkeypatch):
    class P:
        returncode = 128
        stdout = ""

    monkeypatch.setattr(vc.subprocess, "run", lambda *a, **k: P())
    es = [entry()]
    assert vc.changed_entries(es, "origin/main", ROOT / "catalogue.json") == es


def test_changed_entries_vs_file(tmp_path):
    base = tmp_path / "base.json"
    base.write_text(json.dumps(cat(entry(), entry(id="z.other"))))
    new = [entry(version="2.2.0"), entry(id="z.other"), entry(id="zz.new")]
    assert [e["id"] for e in vc.changed_entries_vs_file(new, base)] == ["openhop.openbot", "zz.new"]
    assert vc.changed_entries_vs_file(new, tmp_path / "missing.json") == new
    (tmp_path / "junk.json").write_text('{"plugins": 3}')
    assert vc.changed_entries_vs_file(new, tmp_path / "junk.json") == new


def test_main_baseline_checks_only_changed(tmp_path, monkeypatch):
    blob = make_wheel()
    good = wheel_entry(blob)
    other = entry(id="z.other", repository="x/other",
                  wheel_url="https://github.com/x/other/releases/download/v1/o-2.1.0-py3-none-any.whl")
    base = tmp_path / "base.json"
    base.write_text(json.dumps(cat(other)))
    pr = tmp_path / "pr.json"
    pr.write_text(json.dumps(cat(good, other)))
    fetched = []

    def opener(url):
        fetched.append(url)
        return FakeResp(blob)

    monkeypatch.setattr(vc, "_open_url", opener)
    assert vc.main(["--catalogue", str(pr), "--check-wheels", "--baseline", str(base)]) == 0
    assert fetched == [good["wheel_url"]]  # the unchanged entry is not downloaded


def test_main_baseline_and_changed_since_exclusive(tmp_path):
    with pytest.raises(SystemExit):
        vc.main(["--check-wheels", "--baseline", "a", "--changed-since", "origin/main"])


def test_own_entry_may_come_from_texasmesh():
    for repo in vc.OWN_REPOSITORIES:
        good = entry(id="opencatalog", repository=repo,
                     wheel_url=f"https://github.com/{repo}/releases/download/v1/o-2.1.0-py3-none-any.whl")
        assert not [e for e in vc._entry_errors(good) if "must have repository" in e]
    bad = entry(id="opencatalog", repository="evil/openhop-opencatalog-plugin",
                wheel_url="https://github.com/evil/openhop-opencatalog-plugin/releases/download/v1/o-2.1.0-py3-none-any.whl")
    assert [e for e in vc._entry_errors(bad) if "must have repository" in e]
