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
    redefinitions ×2, and one test-file annotation error from PR #5.

## Item 1 — reproducible pinned stack on this server (decision gate)

Options, in order of preference:

1. **User-local Python 3.12 via a standalone installer** (`uv python
   install 3.12` — Astral uv fetched into the agent user space, no
   sudo, no system change), then Poetry (installed into that venv)
   with `POETRY_VIRTUALENVS_PATH` pointed at a scratch dir:
   `poetry install --extras pipeline` should resolve from the lock
   (numpy 1.26.4 ships cp312 wheels). Verification: pinned
   `pytest`/`ruff 0.3.7`/`mypy 1.20` runs mirroring CI exactly.
   Risks: network fetch of interpreter + wheels; disk space; treat
   the whole env as disposable tooling (nothing committed).
2. **pyenv/source build of 3.11/3.12** — slower, needs build deps;
   only if uv is rejected.
3. **Do nothing locally** — accept CI as the only pinned verification
   (status quo). Explicitly rejected as the default if option 1 works,
   because every PR cycle currently discovers pinned-stack issues
   (e.g. ruff E721) only after push.

Deliverable if option 1: a short `docs/dev-environment.md` recording
the exact commands, plus `.gitignore` entries for the scratch venv
paths if they're inside the repo (prefer outside: `/tmp` or
`~/.venvs`).

## Item 2 — mypy for data_pipeline (pure code/config)

1. **Red first:** fix the 12 measured errors. The `cli.py:620` one is a
   real bug — inspect the dispatch branch, fix the import/call to the
   actual `fetch_un_population` API, add a test that exercises that CLI
   path offline. `faostat` object errors: annotate the JSON structures
   (`dict[str, Any]` casts) where reality demands it.
2. Re-measure with the scratch config (follow_imports=skip is weaker
   than CI's eventual setting — also run a full follow-imports pass
   and triage; fix or explicitly annotate the long tail, no silent
   `type: ignore` sprawl without comments).
3. **Tighten config:** remove `data_pipeline.*` from the mypy
   `ignore_errors` override in `pyproject.toml` (keep the `tests.*`
   exclusion initially), add `mypy data_pipeline/` (or extend the
   existing CI mypy step) to `.github/workflows/ci.yml` pipeline job.
   Verify under *both* local mypy 2.4.1 and pinned 1.20.0 (CI) —
   version differences in diagnostics are expected; CI is arbiter.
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
- Removing the mypy override may surface follow-imports errors beyond
  the measured 12 (the scratch measure used `follow_imports=skip`);
  budget a triage pass before committing to the config change — if the
  tail is huge, land the 12 fixes + CI step on the touched files only
  (`mypy <files>`) and keep the blanket override for the rest.
- `cli.py:620` fix must preserve CLI behaviour for the working
  dispatch paths (existing CLI tests are the guardrail).
