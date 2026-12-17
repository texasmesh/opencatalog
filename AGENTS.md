# AGENTS.md

Instructions for AI coding agents (Claude Code, Codex, Copilot and others)
working in this repository. People are welcome to read it too.

This repository is the **catalogue**: `catalogue.json` is the list of plugins
that every openCatalog install reads from `main`. A merge here reaches other
people's repeaters within minutes, so the rules are strict. The README is the
full reference ("Listing a plugin", "Updating a plugin", "Validating
locally"); follow it. The org-wide
[CONTRIBUTING.md](https://github.com/texasmesh/.github/blob/main/CONTRIBUTING.md)
applies to tooling changes.

## Two kinds of pull request, never mixed

- **Catalogue PR:** changes `catalogue.json` and nothing else. CI's
  `catalogue-gate: catalogue-only` check fails a PR that touches any other
  file alongside it. Use `.github/pull_request_template.md`.
- **Tooling PR:** changes `scripts/`, `tests/`, `schema/`, `.github/` or docs,
  and never `catalogue.json`. These follow CONTRIBUTING.md: tests with every
  behaviour change, `pytest` passing. The maintainer reviews them as tooling
  changes and merges them by hand.

## Updating a plugin to a new version

1. Check the release exists and finished building: its assets include the
   wheel, `<wheel>.sha256` and `catalogue-entry.json`.

   ```sh
   gh release view vX.Y.Z -R <owner>/<repo> --json assets --jq '.assets[].name'
   gh release download vX.Y.Z -R <owner>/<repo> -p catalogue-entry.json \
     -O /tmp/entry.json --clobber || exit 1   # stop if the download fails
   ```

2. Replace that plugin's entry with the release's `catalogue-entry.json`,
   keeping the existing key order and the file's exact formatting (2-space
   indent, UTF-8 kept as is, trailing newline). Never type a `sha256`,
   `wheel_url` or `source_revision` by hand:

   ```sh
   python3 - <<'PY'
   import json
   path = "catalogue.json"
   doc = json.load(open(path, encoding="utf-8"))
   new = json.load(open("/tmp/entry.json", encoding="utf-8"))
   for i, old in enumerate(doc["plugins"]):
       if old["id"] == new["id"]:
           # Release-specific fields must come from this release, never the old entry.
           missing = [k for k in ("version", "wheel_url", "sha256", "source_revision")
                      if k in old and k not in new]
           if missing:
               raise SystemExit("release entry lacks " + ", ".join(missing) + ": stop and ask")
           doc["plugins"][i] = {k: new.get(k, old[k]) for k in old} | {
               k: v for k, v in new.items() if k not in old}
           break
   else:
       raise SystemExit("no entry with id " + new["id"])
   open(path, "w", encoding="utf-8").write(json.dumps(doc, indent=2, ensure_ascii=False) + "\n")
   PY
   ```

3. Check the diff: an update changes only `version`, `wheel_url`, `sha256`
   and `source_revision`. If anything else changes (`repository`, `id`,
   `name`, `description`, links), stop and say so in the PR: that is a
   maintainer decision, not an update.
4. Validate. Both must pass:

   ```sh
   python scripts/validate_catalogue.py
   python scripts/validate_catalogue.py --check-wheels <id>
   ```

   `--check-wheels` downloads the wheel and checks its sha256 and manifest.
   Report the output in the PR.
5. Branch `<id>-<version>`, one plugin per PR, title `<Name> <version>`.
   Fill in the PR template, link the release, and tick only what you did.

## Adding a new plugin

Prepare the PR the same way, from the plugin's `catalogue-entry.json`,
inserted so `plugins` stays sorted by `id`. Whether a plugin is listed at all
is the maintainer's decision: say in the PR what the plugin does, link its
source, and never tick "I have read the plugin's source" on the maintainer's
behalf.

## Never

- Never change `catalogue.json` and another file in the same PR.
- Never hand-edit `sha256`, `wheel_url`, `version` or `source_revision`.
- Never change the `opencatalog` entry's `repository` away from
  `zfouts/openhop-opencatalog-plugin`. openCatalog 1.2.0 and older trust
  their own entry only from there; the move to `texasmesh` is held open on
  purpose (PR #30) until the maintainer decides.
- Never remove an entry, or change an entry's `id` or `repository`, without
  the maintainer asking for it in an issue.
- Never edit `.github/workflows/catalogue-gate.yml` in a catalogue PR, and
  never weaken the validator or its tests to make an entry pass.
- Never merge. `main` requires code-owner review; the maintainer merges.
- Never put secrets, tokens or real people's data in a PR. Example callsign:
  `N0CALL`.

## Tooling checks

```sh
python scripts/validate_catalogue.py
pip install pytest==9.2.0 && pytest
```

The validator is standard-library only (Python 3.12) and must stay at least
as strict as openCatalog's parser.
