<!-- HC-AI | ticket: FDD-TOOL-CODEMAP -->
# PyPI Release Runbook

How to publish a new version of `codebase-map` (PyPI name `codebase-map`) from start to finish.
Written for a maintainer who has never released this package.

**How a release works in one sentence:** you bump the version in a PR, merge it to `main`, push a
tag `vX.Y.Z` on the merge commit, and the GitHub Actions workflow `Publish to PyPI`
(`.github/workflows/publish-pypi.yml`) builds and uploads the package.

Repo: https://github.com/hypercommerce-vn/codebase-map
PyPI: https://pypi.org/project/codebase-map/

---

## 0. Things to know before you start

- **Publishing is triggered only by pushing a tag matching `v*`.** Merging to `main` does not publish.
- **The workflow does not run tests and does not check that the tag matches the package version.**
  It only builds (`python -m build`), runs `twine check dist/*`, and uploads. Version mismatches and
  broken code are caught by you (this runbook), not by the workflow.
- **Current state (verified 2026-11-29): the next release cannot be `v2.5.0`.** The tag `v2.5.0`
  already exists (April 2026, the plugin-marketplace bundle) and its `Publish to PyPI` run FAILED,
  so nothing was uploaded. PyPI has only `2.2.1`, `2.3.0`, `2.4.0`, and `pyproject.toml` is still
  `2.4.0`. The newest version on PyPI is therefore 2.4.0, but the newest git tag is `v2.5.0`.
  Reusing that tag name would mean moving a tag that was already pushed. Instead pick a version
  with no existing tag (for example `2.5.1` or `2.6.0`). The choice is the maintainer's / CEO's.
- **Published 2.4.0 ships a broken MCP server.** Its extra is an uncapped `mcp>=1.27.0`, so a fresh
  install pulls mcp SDK 2.x, and `cbm-mcp` crashes at import. The first release containing the
  `mcp>=1.27.0,<2` cap is the minimum the plugins need (Step 2b). Workaround for users of 2.4.0
  who cannot upgrade yet is in section 3.
- **The version comes from `pyproject.toml`, not from the tag.** If the tag says `v2.6.0` but
  `pyproject.toml` says `2.5.0`, the workflow builds and tries to upload `2.5.0`.
- **PyPI files are immutable.** A version, once uploaded (even if later deleted), can never be
  uploaded again. Get it right before tagging. See section 5.
- **Authentication:** the publish step passes `password: ${{ secrets.PYPI_API_TOKEN }}` to
  `pypa/gh-action-pypi-publish@release/v1`, and the job runs in the GitHub environment `pypi`.
  So the workflow authenticates with a **PyPI API token stored as the repository (or `pypi`
  environment) secret `PYPI_API_TOKEN`**. The job also requests `id-token: write` (a leftover for
  OIDC trusted publishing, commented "preferred"), but while a non-empty `password` is supplied the
  token is what is used. Never paste the token in a PR, issue, chat, or file.
- Project rules that apply to the release PR (from `CLAUDE.md` / `CONTRIBUTING.md`): never push
  directly to `main`; every change goes through a PR; Conventional Commits; lint gate must pass.

## 1. Preconditions

Check all of these before starting.

- [ ] **Who may release:** a maintainer with (a) permission to merge PRs into `main`, (b) permission
      to push tags to `hypercommerce-vn/codebase-map`, and (c) the CEO's approval for the release
      (project rule: every PR is CEO-approved after the review gate). Repo secrets
      (`PYPI_API_TOKEN`) and the `pypi` environment are managed by repo admins.
- [ ] **GitHub billing is healthy.** Actions are blocked if the org has a billing problem (CI jobs
      that fail in under 5 seconds are the typical sign). Check Settings > Billing before blaming code.
- [ ] **`main` is clean and green.** On the latest `main` commit, the CI workflow
      (`.github/workflows/ci.yml`, jobs `lint`, `test`, `generate`, `website`, `pipx-smoke`) is passing:

```bash
git fetch origin --tags
gh run list --workflow "CI — Codebase Map" --branch main --limit 3
```

- [ ] **Local tools available:** `git`, `gh` (authenticated), Python 3.10+, `pipx`.
- [ ] **Everything you want released is already merged to `main`.**
- [ ] **The next version is unused.** Pick `X.Y.Z` and confirm neither a tag nor a PyPI release
      exists:

```bash
git tag --list 'v*'
curl -s -o /dev/null -w "%{http_code}\n" https://pypi.org/pypi/codebase-map/X.Y.Z/json   # expect 404
```

Versioning: semantic (`MAJOR.MINOR.PATCH`). Existing tags look like `v2.4.0` and `v2.5.0` (the
latter never reached PyPI, see section 0), annotated, with a message `Release vX.Y.Z — <title>`.
The latest tag is not the latest PyPI version: list both before choosing.

## 2. Step by step

Replace `X.Y.Z` with the new version (for example `2.6.0`; not `2.5.0`, see section 0) everywhere
below.

### Step 1. Create a release branch from fresh `main`

```bash
git switch main
git pull --ff-only origin main
git switch -c chore/release-vX.Y.Z
```

### Step 2. Bump the version in every place it lives

Place (file) | What to change
--- | ---
`pyproject.toml` | `version = "X.Y.Z"` under `[project]` (this is the value PyPI publishes)
`codebase_map/__init__.py` | `__version__ = "X.Y.Z"` (shown by `codebase-map --version`, used by `website/build.py`)
`mcp_server/__init__.py` | `__version__ = "X.Y.Z"` (reported by the `cbm-mcp` server)
`README.md` | Header line `**Version:** X.Y.Z` (near line 5) and footer line `*Version X.Y.Z · Published YYYY-MM-DD*` (near line 274)

`pytest tests/codebase_map/test_version_sync.py` checks three of these locations
(`pyproject.toml`, `codebase_map/__init__.py`, `mcp_server/__init__.py`) agree with each other. It
does not look at `README.md`: the two README version lines stay a manual step.

Find them all (this must list only the files above plus historic docs; fix anything that is a live
version declaration):

```bash
grep -rnE "version\s*=\s*\"[0-9]+\.[0-9]+\.[0-9]+\"|__version__\s*=|\*\*Version:\*\*|Version [0-9]+\.[0-9]+\.[0-9]+ ·" \
  pyproject.toml codebase_map/__init__.py mcp_server/__init__.py README.md
```

`plugins/*/manifest.json` carry their own plugin version numbers; do not bump them as part of the
PyPI version.

### Step 2b. Raise the plugin minimum (first release that carries the `mcp<2` cap)

The plugins install `codebase-map[mcp]>=2.4.0`, and 2.4.0 has a broken MCP server (section 0). The
first release containing `mcp>=1.27.0,<2` is the minimum the plugins need, so in that release raise
`>=2.4.0` to `>=X.Y.Z` in every file below (verify with
`grep -rn "codebase-map\[mcp\]>=2.4.0" plugins claude-plugins-repo integrations`):

- `plugins/codebase-map/manifest.json`, `plugins/codebase-map-saas/manifest.json`,
  `plugins/codebase-map-ai-agent/manifest.json`
- `plugins/codebase-map/hooks/post-install.sh`, `plugins/codebase-map-saas/hooks/post-install.sh`,
  `plugins/codebase-map-ai-agent/hooks/post-install.sh`
- `plugins/codebase-map/README.md`, `plugins/codebase-map-saas/README.md`,
  `plugins/codebase-map-ai-agent/README.md`
- the same nine files under `claude-plugins-repo/plugins/`, plus
  `claude-plugins-repo/PUBLISH_INSTRUCTIONS.md`

`claude-plugins-repo/` mirrors a separately published plugin repository: changing it here does not
update that repository. It needs its own sync and publish after this release is on PyPI.

### Step 3. Write the release notes

Create `docs/releases/vX.Y.Z.md`, following the format of `docs/releases/v2.4.0.md`:

```markdown
# Release vX.Y.Z — <Short title>

**Release date:** YYYY-MM-DD
**PyPI:** https://pypi.org/project/codebase-map/X.Y.Z/
**Install:** `pipx install "codebase-map==X.Y.Z"`
**Previous:** vA.B.C

## Highlights
## What's new
## Upgrade notes
## Compatibility
## Full changelog
```

Fill in real PR numbers in the changelog (use `git log --oneline vA.B.C..HEAD`).

### Step 4. Run the lint and test gates locally

CI pins `black==24.10.0` and `isort==5.13.2`; use those exact versions in a throwaway venv (a shared
venv with other versions gives false results).

```bash
python -m venv /tmp/cbm-release-venv
source /tmp/cbm-release-venv/bin/activate
pip install "black==24.10.0" "isort==5.13.2" flake8
pip install -e ".[dev,mcp]"
black --check --target-version py310 codebase_map/
isort --check --profile black codebase_map/
flake8 codebase_map/ --exclude=codebase_map/exporters/d3.v7.min.js
pytest tests/ -q
codebase-map --version        # must print: codebase-map X.Y.Z
```

Then check that the package builds and passes PyPI's metadata check, and that the version in the
built files is the one you intend:

```bash
pip install build twine
rm -rf dist build
python -m build
twine check dist/*
ls dist/        # expect codebase_map-X.Y.Z-py3-none-any.whl and codebase_map-X.Y.Z.tar.gz
deactivate
```

Delete `dist/` and `build/` afterwards (do not commit them).

### Step 5. Commit and open the release PR

Conventional Commits, with the AI marker comment rule from `CLAUDE.md` applying only to code blocks
you generate.

```bash
git add pyproject.toml codebase_map/__init__.py mcp_server/__init__.py README.md docs/releases/vX.Y.Z.md
git commit -m "chore(release): vX.Y.Z"
git push -u origin chore/release-vX.Y.Z
gh pr create --base main --title "chore(release): vX.Y.Z" --body "Version bump to X.Y.Z + docs/releases/vX.Y.Z.md. After merge: tag vX.Y.Z to trigger Publish to PyPI."
```

Project rules also require the review gate (`/review-gate`: Tester, CTO, Designer) and CEO approval
before the merge, and the board (`project/board.html`) and `BRIEF.md` updated to reflect the
release (Board is the single source of truth). Do those in the same PR or a follow-up PR.

### Step 6. Wait for CI, then merge

```bash
gh pr checks --watch
```

When all checks are green and approvals are in, merge the PR on GitHub (merge commit, as past
releases did: "Merge pull request #N ..."). Do not push to `main` directly.

### Step 7. Tag the merge commit

The tag must point at the commit on `main` that contains the version bump.

```bash
git switch main
git pull --ff-only origin main
grep -n '^version' pyproject.toml            # must show X.Y.Z
git log -1 --oneline                          # must be the release merge commit
git tag -a vX.Y.Z -m "Release vX.Y.Z — <Short title>"
git show vX.Y.Z --stat | head -5              # sanity check
git push origin vX.Y.Z
```

Pushing the tag is the point of no return: it starts the publish.

### Step 8. What the workflow does after the tag

Workflow `Publish to PyPI` (`.github/workflows/publish-pypi.yml`), one job `publish` on
`ubuntu-latest`, environment `pypi`:

1. Checks out the tagged commit.
2. Sets up Python 3.11.
3. `pip install --upgrade build twine`.
4. `python -m build` (sdist + wheel into `dist/`).
5. `twine check dist/*`.
6. Uploads to PyPI with `pypa/gh-action-pypi-publish@release/v1` using the `PYPI_API_TOKEN` secret.

If the `pypi` environment has required reviewers configured (check Settings > Environments > pypi),
the job waits for an approval click before running. Nothing in the repo indicates whether it does.

### Step 9. Watch it

```bash
gh run list --workflow "Publish to PyPI" --limit 3
gh run watch $(gh run list --workflow "Publish to PyPI" --limit 1 --json databaseId --jq '.[0].databaseId')
```

The last successful release took about 30 seconds (v2.4.0, per `BRIEF.md`). When it finishes green,
go to section 3.

### Step 10. Create the GitHub release (optional but recommended)

```bash
gh release create vX.Y.Z --title "vX.Y.Z — <Short title>" --notes-file docs/releases/vX.Y.Z.md
```

## 3. Verify after publish

PyPI can take a minute to show the new version.

1. **PyPI page and metadata:**

```bash
curl -s https://pypi.org/pypi/codebase-map/json | python3 -c "import sys,json; print(json.load(sys.stdin)['info']['version'])"
```

   Expect `X.Y.Z`. Also open https://pypi.org/project/codebase-map/X.Y.Z/ and check that the
   description renders and both files (wheel and sdist) are listed.

2. **Install in a clean environment** (new temp directory, fresh pipx environment, pinned version):

```bash
pipx uninstall codebase-map 2>/dev/null
pipx install "codebase-map==X.Y.Z"
codebase-map --version        # expect: codebase-map X.Y.Z
codebase-map --help
```

   If pip says no matching distribution, wait a minute and retry with
   `pipx install --pip-args="--no-cache-dir" "codebase-map==X.Y.Z"`.

3. **MCP extra and entry point:**

```bash
pipx uninstall codebase-map
pipx install "codebase-map[mcp]==X.Y.Z"
which cbm-mcp                              # must resolve to a path
python3 - <<'EOF'
import importlib.metadata as m
print(m.version("codebase-map"), [e.name for e in m.entry_points(group="console_scripts") if e.name in ("codebase-map","cbm-mcp")])
EOF
```

   Check that the server starts, without hanging and without `timeout` (macOS has none): close its
   stdin so it sees end of input and exits.

```bash
cbm-mcp </dev/null; echo $?                # must print 0
```

   A healthy server initialises, reads EOF and exits 0. A non-zero code (for example an
   `AttributeError` about `list_tools` at import) means an incompatible mcp SDK. The `[mcp]` extra
   pulls `mcp>=1.27.0,<2` from the fixed release on; 2.4.0 has no `<2` cap.

   **Workaround for users stuck on 2.4.0** (tested 2026-11-29 in an isolated pipx home:
   `cbm-mcp </dev/null` exited 1 with mcp 2.3.0, and exited 0 after the command below, mcp 1.30.0):

```bash
pipx inject --force codebase-map 'mcp<2'
cbm-mcp </dev/null; echo $?                # 0
```

4. **Optional smoke test of the real output:**

```bash
codebase-map generate --help
```

5. Restore your own install afterwards if you want a different version or an editable checkout.

## 4. Post-release housekeeping

- Update `BRIEF.md` and `project/board.html` (release row, PR history, decisions) through a PR.
- Re-check that `docs/releases/vX.Y.Z.md` says the PyPI page is live (v2.4.0 notes were written
  with "pending tag push").

## 5. Failure handling

### 5.1 The workflow fails

Open the run (`gh run view <run-id> --log-failed`) and find the failing step.

| Failing step | Likely cause | Fix |
| --- | --- | --- |
| Jobs end in seconds, never start | GitHub billing/Actions blocked, or environment approval pending | Fix billing, or approve in Actions |
| Build sdist + wheel | Broken packaging or `pyproject.toml` | Fix on a branch via PR, merge, then see "retag" below |
| Check distribution (`twine check`) | Invalid metadata (for example README) | Same as above |
| Publish: `403` / invalid token / auth error | `PYPI_API_TOKEN` missing, expired, or scoped to the wrong project | Ask a repo admin to create a new project-scoped token on PyPI and update the secret. Then re-run the job (below) |
| Publish: `400 File already exists` | That version is already on PyPI (the tag points at a commit whose `pyproject.toml` still has an old version, or you re-ran after success) | Version cannot be reused. Bump to a new version (5.2) |

If nothing was uploaded and the cause was external (token, billing, transient network), re-run
without changing anything:

```bash
gh run rerun <run-id> --failed
```

If you must change code, nothing was uploaded, and the tag points at a bad commit, fix via a PR,
then move the tag (5.3). If the failure was only in the upload and the version never reached PyPI,
you may reuse the same version number.

### 5.2 The wrong version or a bad build was uploaded

PyPI never lets you overwrite or reuse a filename, even after deleting the release. Do not try to
re-upload the same version. Instead:

1. **Yank** the bad release so installers skip it unless pinned exactly. On PyPI:
   https://pypi.org/manage/project/codebase-map/releases/ > the release > Options > Yank, with a reason.
   (Do not delete unless there is a security or legal reason; deletion does not free the version
   number anyway.)
2. **Ship a patch release** with the next version number (for example `X.Y.(Z+1)`) by following
   sections 2 and 3 again. In its release notes, say what went wrong and which version it supersedes.
3. Fix the tag naming only if it is wrong in git (5.3). Keep the tag for the yanked release; do not
   delete history of what was published.

### 5.3 The tag was pushed on the wrong commit

First check whether PyPI already has the version (`curl -s -o /dev/null -w "%{http_code}\n"
https://pypi.org/pypi/codebase-map/X.Y.Z/json`).

- **Not on PyPI (workflow failed or was cancelled or never started):** you may move the tag.
  Delete it remotely and locally, then re-tag the correct commit. This starts a new publish run.

```bash
git push --delete origin vX.Y.Z
git tag -d vX.Y.Z
git switch main && git pull --ff-only origin main
git tag -a vX.Y.Z <correct-commit-sha> -m "Release vX.Y.Z — <Short title>"
git push origin vX.Y.Z
```

- **Already on PyPI:** do not move the tag, since it would no longer describe the uploaded files.
  Treat it as a bad release: yank and publish a patch version (5.2).
- **Tag name typo (for example `v2.6` or `V2.6.0`):** a tag that starts with `v` still triggers a
  publish and the version comes from `pyproject.toml`. Delete the typo tag remotely and locally as
  above, check PyPI to see whether a publish happened, and proceed according to the two cases above.

## 6. Release checklist

Copy this into the release PR description.

- [ ] `main` is green; `PYPI_API_TOKEN` secret exists; GitHub billing is fine
- [ ] Version `X.Y.Z` is unused (no git tag, PyPI returns 404 for it)
- [ ] Version bumped in: `pyproject.toml`, `codebase_map/__init__.py`, `mcp_server/__init__.py`, `README.md` (2 places)
- [ ] `docs/releases/vX.Y.Z.md` written
- [ ] If this release carries the `mcp<2` cap: plugin minimum raised (Step 2b) and `claude-plugins-repo` sync planned
- [ ] Local gates pass with pinned black 24.10.0 / isort 5.13.2 / flake8; `pytest tests/ -q` green
- [ ] `python -m build` and `twine check dist/*` pass; `codebase-map --version` prints `X.Y.Z`
- [ ] Release PR reviewed (review gate), CEO approved, CI green, merged (never pushed to `main`)
- [ ] `git tag -a vX.Y.Z` created on the merge commit, then `git push origin vX.Y.Z`
- [ ] Workflow `Publish to PyPI` finished green
- [ ] PyPI page shows `X.Y.Z` with wheel + sdist
- [ ] `pipx install "codebase-map==X.Y.Z"` works in a clean env; `codebase-map --version` and `--help` OK
- [ ] `pipx install "codebase-map[mcp]==X.Y.Z"` works; `cbm-mcp </dev/null; echo $?` prints 0
- [ ] GitHub release created; `BRIEF.md` and `project/board.html` updated via PR
