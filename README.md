# opencatalog

The plugin list behind **openCatalog**, an openHop Repeater plugin that browses, installs and updates other plugins.

`catalogue.json` on `main` is the list. openCatalog fetches it from:

```
https://raw.githubusercontent.com/texasmesh/opencatalog/main/catalogue.json
```

The format is **schema 2**, the same as openHop's official
[plugin catalogue](https://github.com/openhop-dev/openhop-plugin-catalogue), so an entry works in both. The JSON schema is in `schema/catalogue.schema.json`.

## Listing a plugin

Open a pull request that adds one entry to `plugins` in `catalogue.json`, keeping the list sorted by `id`. The PR must change `catalogue.json` and nothing else; CI fails a PR that mixes it with other files.

The easiest way to produce the entry is to let your plugin's release CI emit it. OpenBot's CI attaches a `catalogue-entry.json` to each GitHub Release:

```
gh release download vX.Y.Z -R <owner>/<repo> -p catalogue-entry.json
```

Paste its contents into `plugins`. If you write it by hand, these are the fields:

| Field | Required | Rule |
|---|---|---|
| `id` | yes | `[a-z0-9][a-z0-9._-]*`, up to 64 characters, unique; must equal the `id` in the wheel's `openhop-plugin.json` |
| `name` | yes | 1-64 characters |
| `description` | yes | up to 2000 characters (may be empty) |
| `repository` | yes | `owner/repo`, up to 100 characters, unique ignoring case |
| `version` | yes | `X.Y.Z` (optional pre-release/build suffix), up to 64 characters, also a valid PEP 440 version; must equal the manifest `version` |
| `wheel_url` | yes | see below, up to 500 characters, unique ignoring case |
| `sha256` | yes | 64 lowercase hex characters of the wheel file |
| `category` | no | up to 32 characters |
| `logo`, `homepage` | no | `https://` URLs, up to 500 characters |
| `tags` | no | up to 16 unique strings of up to 32 characters |
| `distribution` | no | Python distribution name, up to 100 characters |
| `source_revision` | no | 40-character commit hash the wheel was built from |
| `min_repeater_version` | no | `X.Y.Z` |

No other fields are allowed. Strings must not have leading or trailing whitespace or control characters (`description` may contain line breaks and tabs inside it). Every pattern must match the whole value.

**Wheel rules.** The wheel must be a GitHub Release asset of the same repository as `repository`:

```
https://github.com/<owner>/<repo>/releases/download/<tag>/<file>.whl
```

No query string, fragment, `%`-escape or whitespace. `<tag>` matches `[A-Za-z0-9][A-Za-z0-9._+-]*`. The file name matches `[A-Za-z0-9_.+-]+.whl` and contains `-<version>-`. The wheel must contain exactly one `<name>.data/data/share/openhop/plugins/<id>/openhop-plugin.json`, with the same `id` and `version` as the entry. Every entry is pinned to a specific `version`, `wheel_url` and `sha256`; there is no "latest".

The entry with id `opencatalog` must have repository `zfouts/openhop-opencatalog-plugin` or `texasmesh/openhop-opencatalog-plugin` (the repos are moving to texasmesh; openCatalog 1.2.1 and later accept either, older versions only `zfouts/`, so this catalogue keeps `zfouts/` until they have updated).

## Updating a plugin

Publish a new release, then open a PR that changes `version`, `wheel_url` and `sha256` (and `source_revision` if you use it) in your entry. Don't change `repository` or `id` in an update.

## Validating locally

Python 3.12, standard library only:

```
python scripts/validate_catalogue.py                    # rules
python scripts/validate_catalogue.py --check-wheels     # also downloads every wheel
python scripts/validate_catalogue.py --check-wheels openhop.openbot
python scripts/validate_catalogue.py --check-wheels --changed-since origin/main
python scripts/validate_catalogue.py --catalogue pr.json --check-wheels --baseline catalogue.json
pip install pytest==9.2.0 && pytest                     # validator tests
```

`--check-wheels` downloads each wheel over HTTPS (100 MiB cap), checks the sha256, and checks the manifest. `--changed-since REF` limits it to entries new or changed against `catalogue.json` at a git ref, `--baseline PATH` against a catalogue file.

CI has two workflows:

- **`catalogue-gate`** (`.github/workflows/catalogue-gate.yml`) is the merge gate. On every PR it validates the PR's `catalogue.json` with the validator from `main`, verifies the wheels of new or changed entries, and fails a PR that changes `catalogue.json` together with any other file. Its checks are `catalogue-gate: validate` and `catalogue-gate: catalogue-only`.
- **`validate`** (`.github/workflows/validate.yml`) runs the tests and the validator from the PR itself, on PRs and pushes to `main`. It checks changes to the tooling. It is not a gate: a PR controls the code it runs.

The openCatalog plugin drops an invalid entry with a warning. CI here fails on it instead, so a bad entry never reaches `main`.

## Review policy

The maintainer reviews every PR. Merging to `main` is the approval, and there is no separate publish step. `raw.githubusercontent.com` caches, so a merge shows up in openCatalog within a few minutes.

Listing is not an endorsement or security audit of a plugin's code, but only plugins whose source the maintainer is willing to point people at get merged.

**Branch protection.** Protect `main` with these settings:

- Require a pull request before merging, with at least one approval and **Require review from Code Owners** (`.github/CODEOWNERS` makes the maintainer the owner of every path).
- Require status checks to pass: `catalogue-gate: validate` and `catalogue-gate: catalogue-only`. Add `validate` too if you like; it is useful, not a gate.
- Do not allow force pushes or deletions, and apply the rules to administrators.

**How the gate is protected.** The gate runs on `pull_request`. It checks out the PR's *base* commit and runs that commit's validator. It reads the PR's `catalogue.json` only as data (`git cat-file`) and lists the changed paths with `git diff`, and it never runs PR code. Its token is read-only (`permissions: contents: read`), it uses no secrets, and every `${{ }}` value reaches the shell through `env:`. One limit is accepted: on `pull_request` the workflow file itself comes from the PR, so a PR that edits `catalogue-gate.yml` can change its own check. `pull_request_target` would close that gap, but GitHub blocks it on public repositories by default, and this repo doesn't enable it. The backstop is code-owner review of every PR, plus the `catalogue-only` job, which fails any PR that changes `catalogue.json` together with other files. Review any PR that touches `.github/`, `scripts/` or `tests/` as a tooling change.

## Run your own catalogue

Anyone can run a catalogue. Fork this repository, which keeps the schema, the validator and the CI workflow, and list plugins in your fork's `catalogue.json` through pull requests. Keep the CI, change `.github/CODEOWNERS` to your own account, and protect `main` as described above.

Then, in openCatalog's **Settings**, set **Catalogue repository** to `owner/repo` and **Branch or tag** to the branch (default `main`), save, and press **Refresh catalogue now**. A merge can take a few minutes to appear because of the `raw.githubusercontent.com` cache.

If your catalogue lists openCatalog, the entry with id `opencatalog` must keep repository `zfouts/openhop-opencatalog-plugin`. openCatalog enforces this and drops any other. For the full steps, see [docs/SETUP.md](https://github.com/zfouts/openhop-opencatalog-plugin/blob/main/docs/SETUP.md#run-your-own-catalogue).

## Support

If this catalogue is useful to you, you can [buy me a coffee](https://buymeacoffee.com/zfouts).

## License

MIT, see `LICENSE`.
