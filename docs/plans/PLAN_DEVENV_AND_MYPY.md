# Plan: local pinned-stack dev environment + mypy for data_pipeline

**Status: PLAN ONLY — awaiting approval. Two independent items; item 1
needs an owner decision on tooling, item 2 is pure code/config.**

## Background (verified 2026-12-15)

- This server has only Python 3.14 (pip venv, `pip install -e ".[pipeline]"`).
  Poetry and py3.11/3.12 are absent; the Poetry lockfile pins
  numpy 1.26.4 (no cp314 wheels — verified predecessor constraint), so
  `poetry install` cannot work on the system interpreter. CI (py3.11/
  3.12 + Poetry) is currently the only pinned-stack verification.
- `pyproject.toml` mypy overrides set `ignore_errors = true` for
  `data_pipeline.*` (and tests), so CI mypy (`pyworldx/` only) says
  nothing about the pipeline code. Measured with a scratch config
  (py3.11, follow_imports=skip): **12 errors in 7 files**, including
  two real bugs:
  - `cli.py:620` imports `fetch_all` from `connectors.un_population`,
    which has no such attribute (latent `ImportError` on that dispatch
    path, plus a redefinition);
  - `faostat.py:182,186` object-typed range/iteration errors;
  - plus `manifest.py:51` indexed assignment, `nasa_giss.py:70`
    int/float assignment, `eia.py:85,106`, `outlier_detection.py`
    redefinitions ×2, and one test-file annotation error (commit
  `2ebbcdb`).

## Item 1 — reproducible pinned stack on this server (decision gate)

Options, in order of preference:

1. **User-local Python 3.12 via a standalone installer** (`uv python
   install 3.12` — Astral uv fetched into the agent user space, no
   sudo, no system change; pin the uv version and record its checksum
   guidance in the doc), then Poetry (installed into that venv)
   with `POETRY_VIRTUALENVS_PATH` pointed at `~/.venvs` (not `/tmp` —
   a small tmpfs here): first `poetry check --lock` (cheap insurance
   that pyproject/lock are in sync — `pyproject.toml` and
   `poetry.lock` were last touched in different commits, sync is
   unverified), then `poetry install --extras pipeline` from the lock
   (verified: all 60 locked packages ship cp312/py3/abi3 wheels,
   incl. `numpy-1.26.4-cp312` manylinux x86_64; server is x86_64/glibc
   2.43; `python = "^3.11"` admits 3.12). Verification: pinned
   `pytest`/`ruff 0.3.7`/`mypy 1.20` runs mirroring CI exactly.
   uv gives the 3.12 CI leg only — install 3.11 too, or explicitly
   accept the residual 3.11 gap in the doc. Risks: network fetch of
   interpreter + wheels (egress historically proven, not tested for
   the uv endpoint); disk space; treat the whole env as disposable
   tooling (nothing committed). The uv installer's reachability from
   this server is unverifiable until attempted.
2. **pyenv/source build of 3.11/3.12** — slower, needs build deps;
   only if uv is rejected.
3. **Do nothing locally** — accept CI as the only pinned verification
   (status quo). Explicitly rejected as the default if option 1 works,
   because every PR cycle currently discovers pinned-stack issues
   (e.g. ruff E721) only after push.

Deliverable if option 1: a short `docs/dev-environment.md` recording
the exact commands (pinned uv version, `poetry check --lock` first,
venvs under `~/.venvs`), plus `.gitignore` entries for the scratch venv
paths only if they end up inside the repo (prefer outside).

## Item 2 — mypy for data_pipeline (pure code/config)

1. **Red first:** fix the 12 measured errors. The `cli.py:620` one is a
   real bug — the `_fetch_source` dispatch for `un_population`
   (`cli.py:619-625`) imports a nonexistent `fetch_all` (latent
   `ImportError` when executed; the real API is
   `fetch_un_population(config) -> FetchResult`, single result, not the
   list the branch expects via `results[0]`). Fix the dispatch, add a
   test exercising that CLI path offline (existing offline tests mock
   the connector directly, never the dispatch). Also note the adjacent
   duplicated dead `gcb`/`ssurgo` branches at `cli.py:607-618` found in
   review — clean up or explicitly leave with a comment.
   `faostat` object errors: annotate the JSON structures
   (`dict[str, Any]` casts) where reality demands it.
2. **Re-measure with a pyproject-equivalent strict config** (the
   project's own strict flags, not just the scratch config): reviewer
   replica measured **28 errors / 13 files** on non-test code (strict
   preset includes `no-untyped-def` etc.), vs 16/10 with
   follow-imports=normal. Budget for ~28, not 12. Full tree incl.
   tests is ~478 (mostly `no-untyped-def`) — the `tests.*` exclusion
   stays, so 28 is the relevant number under pinned mypy 1.20 counts
   may differ; CI is arbiter. No silent `type: ignore` sprawl without
   comments.
3. **Tighten config:** remove `data_pipeline.*` from the mypy
   `ignore_errors` override in `pyproject.toml` (keep the `tests.*`
   exclusion initially), add `mypy data_pipeline/` (or extend the
   existing CI mypy step) to `.github/workflows/ci.yml` pipeline job.
   Verify under *both* local mypy 2.4.1 and pinned 1.20.0 (CI).
   Intermediate option if the strict tail fights back: replace the
   blanket `ignore_errors` with a narrower `data_pipeline.*` override
   disabling only `no-untyped-def` (and kin) while keeping the rest of
   strict on, ratcheting later — state which landed in the PR.
4. **Verify:** full default suite, pinned-stack runs if item 1 landed,
   coverage unchanged (type-only + cli fix; cli fix gets a regression
   test that would have caught the ImportError).

## Files touched (expected)

- Item 1: `docs/dev-environment.md` (+ `.gitignore` if needed); no code
- Item 2: `data_pipeline/cli.py`, `connectors/faostat.py`, `eia.py`,
  `nasa_giss.py`, `export/manifest.py`, `transforms/outlier_detection.py`,
  one test annotation, `pyproject.toml` (mypy override),
  `.github/workflows/ci.yml` (mypy step)
- Tests: CLI dispatch regression test in `data_pipeline/tests/test_cli*.py`

## Risks / open questions

- Item 1 installs tooling from the network into user space — owner
  must approve that supply-chain step; nothing is committed.
- Removing the mypy override activates the project's strict preset:
  measured tail is ~28 errors/13 files (strict replica), not the 12
  from the scratch config — budget accordingly, or land the
  intermediate narrower override (step 3) and ratchet.
- `cli.py:620` fix must preserve CLI behaviour for the working
  dispatch paths (existing CLI tests are the guardrail).
