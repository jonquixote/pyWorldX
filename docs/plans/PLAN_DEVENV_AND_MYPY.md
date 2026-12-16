# Plan: local pinned-stack dev environment + mypy for data_pipeline

**Status: IMPLEMENTED 2026-12-15 (branch `agent/mypy-datapipeline`).
Original plan text follows; implementation record is in the appendix.**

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

## Appendix — implementation record (2026-12-15)

Branch `agent/mypy-datapipeline` (base `origin/main` merge `4a0e8fa`).
Commits: fixes → pinned-stubs tail → config+CI → docs (this record).

### Measured counts (reproduced exactly)

- Scratch config (py3.11 target, `follow_imports=skip`, local mypy
  2.4.1): **12 errors / 7 files** — identical to the plan's prior
  measurement (incl. the 1 test-file error).
- Strict replica of the project's own flags, tests excluded: **28
  errors / 13 files** — identical to the reviewer replica
  (10× cli.py no-untyped-def incl. the real bug, 3× faostat, 3× eia,
  2× outlier_detection, 2× nrmsd, 1× each deflation/chain/manifest/
  unido/owid/nasa_giss/gapminder/fred).
- After fixing those 28, the pinned stack (mypy 1.20.0 +
  pandas-stubs, Python 3.12) surfaced a further **32 errors / 9 files**
  invisible locally (`.values` ndarray|ExtensionArray unions,
  groupby-sum stub types, kwargs-Any propagation, ExcelFile
  narrowing): outlier_detection, interpolation, gap_detection,
  nrmsd, chain, imf_weo, edgar, world3_reference, cli. All fixed with
  typing-only casts/renames.

After: **0 errors** under both local mypy 2.4.1 and pinned 1.20.0 on
`data_pipeline/` with the project config; `pyworldx/` core mypy
unchanged-clean under pinned.

### Item 2 outcome — full removal landed (no intermediate override)

- `data_pipeline.*` removed from the `ignore_errors` override in
  `pyproject.toml`. The tests exclusion now reads
  `["tests.*", "data_pipeline.tests.*", "run_world3"]` — explicit
  `data_pipeline.tests.*` is required because `tests.*` does not
  match that module path (this is what kept the ~478-error test tail
  out, as planned). The strict tail (28 local / 32 pinned-stub) was
  under the ~60 threshold, so the intermediate narrower override was
  not needed.
- `.github/workflows/ci.yml`: pipeline job gained
  `poetry run mypy data_pipeline/ --ignore-missing-imports`.
- Real bug fixed: `cli._fetch_source` `un_population` branch now calls
  `fetch_un_population(config) -> FetchResult` (was: nonexistent
  `fetch_all` + `results[0]`). Duplicated dead `gcb`/`ssurgo` branches
  removed. Offline regression test
  `TestCollectUnPopulationDispatch` in
  `data_pipeline/tests/test_cli.py` exercises
  `collect --source un_population` with the connector monkeypatched
  at module level (the old code would ImportError there).
- Discovered while annotating `_fetch_source -> FetchResult`:
  `connectors/usgs.py:fetch_usgs` was annotated `Any -> Any`; now
  `PipelineConfig -> FetchResult` via TYPE_CHECKING imports (runtime
  imports stay lazy, preserving extras-free importability).
- No blanket `type: ignore` added; casts carry explanatory comments.
  Ruff E/F/I clean on all touched files (pinned 0.3.7 and local);
  baseline was 17 pre-existing E/F/I findings on the then-touched
  files under pinned ruff 0.3.7 (18 on the final 21-file set;
  43→0 under local ruff 0.17.7) — stage/version-specific count,
  restated per review.

### Item 1 outcome — spike SUCCEEDED (option 1)

uv 0.13.16 (astral.sh installer) → Python 3.12.16 → Poetry 2.5.3 in
`~/.venvs/poetry312`, project venv under
`~/.venvs/poetry-venvs` (nothing in /tmp or the repo).
`poetry check --lock`: exit 0 (deprecation warnings only; pyproject
and lock are in sync). `poetry install --extras pipeline`: 59
installs from lock. Verification in that env: pinned ruff 0.3.7 clean
on `data_pipeline/`; pinned mypy 1.20.0 clean (above); pipeline tests
437 passed / 20 deselected **at the mypy-branch stage** (integrated
counts have since grown). Full commands and the `.venv`-symlink
`poetry run` gotcha are recorded in `docs/dev-environment.md`.
Residual gap: only the 3.12 CI leg reproduced locally (no 3.11).

### Verification

- Local full default suite after each step: 1337 passed, 1 skipped,
  20 deselected (Python 3.14 venv, mypy-branch stage).
- Pinned pipeline subset: 437 passed (Python 3.12 venv, same stage).

### Overlap note for integration (eia.py)

Another worktree (fragility plan) may also touch `eia.py` error
logging. This branch's eia.py changes are typing-only and minimal:
(1) `params: dict[str, Any]` annotation + 2-line comment in
`fetch_eia`, (2) one blank line removed by ruff I001 import
formatting. No logic/error-handling changes — expect a trivial or
no conflict; if both sides touch `fetch_eia`, take the union
(annotation is orthogonal to logging changes).
