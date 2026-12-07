# Handoff: Claude Code and Cursor

Shared log so two AI tools can work on this project at different times without
overlapping or undoing each other. Humans read it too.

**Files and what each is for**

| File | Purpose | Who writes it |
|---|---|---|
| `HANDOFF.md` (this file) | What each tool did last, what is in flight, what to pick up | Both, every session |
| `STATUS.md` | Current state of the project: build, branch, paths, open items | Update when state changes |
| `PROGRESS.md` | Long running record of builds and decisions | Add an entry per build or decision |
| `docs/adr/` | Architecture decisions | Add an ADR; never rewrite an accepted one |

## Protocol

**Start of a session**
1. `git fetch origin` and `git status -sb`. Read the newest entries below, then `STATUS.md`.
2. If the other tool left work **In flight**, finish or hand it back before starting new work.
3. Work on `master` only. Do not create or check out another branch. If `HEAD` is not `master`, check `master` out before editing.

**End of a session**
1. Commit and push. Do not leave uncommitted changes for the other tool.
2. Add one entry at the top of the log: tool, date, branch and commit, what changed, what is unverified, what is next.
3. Update `STATUS.md` if the build, branch, paths or open items changed.
4. Commit the handoff update with the work.

**Rules for both tools**
- Never commit `.env`. It holds the client secrets (ADR-0004). Check `git check-ignore -v .env`.
- The repo is **public**. No secrets, tokens, tenant data or employee data in commits, docs or test fixtures.
- Do not put the database under an iVistaar-managed folder (lost history on 2026-11-04). `DATABASE_PATH` stays absolute.
- Do not enable `DEMO_MODE` off a developer machine.
- Say plainly what was **not** run or verified. Do not write "tests pass" unless they were run.
- Both tools commit on `master` and push to `origin/master`. Do not open feature branches or pull requests.
- Do not deploy to production without the owner's say-so.
- Line endings: Windows checkout converts LF to CRLF; the warnings are harmless.

## Tool notes

- **Claude Code:** GitHub CLI is installed at `C:\Program Files\GitHub CLI\gh.exe` (signed in as `Tgarner79`; may not be on PATH in an old terminal). Local git identity is the GitHub noreply address.
- **Cursor:** reads `.cursor/rules/handoff.mdc`, which points here. Same repo and same folder.
- **Tests:** the dev environment has no venv yet. To run them: create `.venv`, `pip install -r requirements.txt -r requirements-dev.txt`, then `pytest`.

---

## Log (newest first)

### 2026-12-07 — Claude Code (Sonnet 5.5)
- **Branch:** `master`. Tests only; no application code changed.
- **Why:** a review found the suite red on `master` (27 failed, 9 errors, 154 passed). Fixed to **188 passed, 0 failed** (`pytest`, fresh venv, Python 3.12).
- **Leadership tests (20):** they tested the set-containment hierarchy that was removed on 2026-09-08 ("No tree, no set containment, no descendants walk", `PROGRESS.md`). `nested_orgs()` was never committed. Rewrote them to the current flat-group contract and added `nested_orgs()` back as a fixture; `seed_rollup` now dedupes people across groups. Removed two tests that contradicted the deliberately narrow quality report.
- **Open-access tests (14):** the module, report and collector registries are process-global and refuse a second registration, so every `create_app()` after the first failed. `build()` now clears them first. Production creates one app per process and is unaffected. Two tests also used `/copilot_adoption/`; the real path is `/modules/copilot_adoption/`.
- **CSV export test:** sliced before stripping the BOM. Test bug, not an export bug.
- **CI added:** `.github/workflows/ci.yml` runs on push to `master` and on pull requests (Windows, Python 3.12): ruff on error-class rules only (`E9,F63,F7,F82,F811`), then `pytest`, then `pip-audit` (reported, not blocking). Run `ruff` and `pytest` locally before pushing.
- **Not fixed (review findings still open):** 21 known vulnerabilities in pinned dependencies (pip-audit); no CSRF or security headers; no spreadsheet-formula guard on CSV/Excel export; PDF header values unescaped; `_derive_parents` in `leadership/groups.py` is now dead code; 14 cosmetic ruff findings (unused imports and variables) outside the CI rule set.
- **Next:** dependency bumps (then make the audit step blocking); CSRF and security headers.

### 2026-12-02 — Cursor
- **Branch / commit:** `master`. Fast-forwarded local `master` from `a7ca661` to `8ebec88` (Teams Voice plus the handoff docs). Side branch `teams-voice-module` removed after `origin/master` has those commits. This commit changes the protocol to `master` only.
- **Done:** Owner direction: Cursor and Claude Code both work on `master`. Updated this file, `CLAUDE.md`, `.cursor/rules/handoff.mdc`, `STATUS.md`, and the `PROGRESS.md` header.
- **Not verified:** tests not run. Nothing deployed. Production is still the pre-v29 app until the deploy steps in `STATUS.md` are done.
- **In flight:** none.
- **Next:** run the tests. Deploy only if the owner asks.

### 2026-12-02 — Claude Code (Sonnet 5.5)
- **Branch / commit:** `teams-voice-module` at `d00965f`, PR https://github.com/AtkoreInc/M365Insights/pull/1 open against `master`. Not merged.
- **Done:** connected this folder to `AtkoreInc/M365Insights` (it had no `.git`); verified the unused `leadership/collector.py` removal (collector lives in `groups.py`); restored `static/vendor/` so the commit does not delete it; committed the Teams Voice work (27 files); opened the PR; installed and signed in `gh`; added `STATUS.md` review, this file, and the Cursor rule.
- **Not verified:** the test suite has **not been run** (no venv). No CI exists on the repo.
- **In flight:** none. Working tree clean apart from handoff docs.
- **Next:** run the tests; review and merge PR 1; then the deploy steps in `STATUS.md` "Still open".
- **Flag for owner:** the repo is public and its docs name an internal hostname and server paths; `leadership/collector.py` (already on `master`) contains the tenant schema-extension app ID. Decide whether the repo should be private.

### Earlier
Before this file existed, see `PROGRESS.md` (newest entries first). Work up to
build v29 was done in Cursor.
