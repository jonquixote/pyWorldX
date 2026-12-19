# Plan: Fix the failing test suite

**Status: APPROVED and implemented on `agent/fix-failing-tests`** (plan approved by owner;
implementation follows the fix order in §4, one commit per step, full suite run after each step).
Branch: `agent/fix-failing-tests` (created from `main` @ `95fbb43` "preflight plan update", working tree clean at baseline).

### Approved decisions (owner answers, recorded at approval)

- **Q1:** Use the entire-dataset file. URL is configurable via `PipelineConfig.imf_weo_url`
  / `IMF_WEO_URL` env var (the current release URL is only the overridable config
  default — no GUID hard-coded in connector logic). A 404/HTTP error raises/returns a
  clear `FetchResult(status="error")` naming the URL and status; re-pinning a new
  release is a config/env change, not a code change.
- **Q2:** Select sheets by name (`Countries`, `Country Groups`, `Commodity Prices`),
  skip the cover sheet, derive the vintage label from the release (URL filename →
  cover/sheet title), and test that cover-sheet rows never reach raw parquet.
- **Q3 (recommended default adopted):** store a real sha256 of the downloaded bytes;
  vintage label derived from the release (see Q2).
- **Q4:** Fix centrally in `metadata_db` via a shared ensure-init
  (`CREATE TABLE IF NOT EXISTS` before any read/write), failing test first.
- **Q5:** Mock IMF only. The other 19 live network tests are follow-up work (listed in §7).
  Network tests are excluded by default via `addopts`; live IMF test asserts `> 0` records.
- **Q6 (recommended default adopted):** no CI change in this branch. A scheduled
  `-m network` job (tripwire for URL rot) is follow-up work (§7); until then the live
  test is run manually / with `-m ""`.
- **Q7 (recommended default adopted):** `records_fetched == 2` was a copy-paste error;
  replaced with exact synthetic counts in mocked tests and `> 0` in the live test.
- **Q8:** Plan moved to `docs/plans/PLAN_FIX_TESTS.md` so it is tracked.

Working constraints honoured throughout: Python 3.14 venv (`.venv`,
`pip install -e ".[pipeline]"`), **no Poetry**, no dependency-pin changes,
no `.env`/secrets touched, nothing read from or written to the GRIP-USGS-PIPELINE repo.

---

## 1. Baseline (Step 1 — measured, not assumed)

Commands run in `/srv/agent-work/pyWorldX`:

```
git -c safe.directory=/srv/agent-work/pyWorldX status   # clean, on main → created agent/fix-failing-tests
git -c safe.directory=/srv/agent-work/pyWorldX log -1   # 95fbb43 (HEAD -> main, origin/main) preflight plan update
PATH="$PWD/.venv/bin:$PATH" .venv/bin/pytest -q -rf 2>&1 | tee /tmp/pytest_baseline.txt
```

Result (196 s, Python 3.14.4, pytest 9.2.0, numpy 2.5.5, pandas 2.3.3 — i.e. the pip/3.14
stack, *not* the Poetry lockfile's numpy 1.26.4):

| Passed | Failed | Skipped | Errors | Collected |
|-------:|-------:|--------:|-------:|----------:|
| 1209 | 1 | 1 | 0 | 1211 |

This exactly matches the last-known-good run (1209 passed / 1 skipped / 1 failed), and the
sole failure is the same test: `TestIMFWEOConnector::test_auto_download_works`.
There are **no other failures and no collection errors** to diagnose.

The 1 skip is pre-existing and unrelated: `tests/unit/test_sobol_decomposition.py:187`
("No variable showed non-zero MC variance — model may have no spread with this seed"),
a conditional skip in the core suite.

Warnings (non-failing, see §6): Typer/click deprecation, and a `PytestCacheWarning`
(permission denied writing the pre-existing `.pytest_cache`, which is git-ignored).

**Impact scope:** the failure is confined to `data_pipeline`. All core-engine tests pass;
`pyworldx/` does not import `imf_weo` or `metadata_db` (only lazy imports of
`parquet_store`/`usgs` in `pyworldx/data/bridge.py` and `pyworldx/calibration/empirical.py`).
The core simulation engine is unaffected.

---

## 2. Diagnosis of the one failure (Step 2 — verified in source and live)

Test id: `data_pipeline/tests/test_remaining_connectors.py::TestIMFWEOConnector::test_auto_download_works`

Traceback chain (from `/tmp/pytest_baseline.txt`):

```
data_pipeline/connectors/imf_weo.py:47   r.raise_for_status()
  → requests.exceptions.HTTPError: 404 … https://www.imf.org/-/media/files/publications/weo/weo-database/2025/april/weohistorical.xlsx
data_pipeline/connectors/imf_weo.py:62   record_fetch(...)          # error-handling path
data_pipeline/storage/metadata_db.py:77  conn.execute("INSERT INTO fetch_log …")
  → sqlite3.OperationalError: no such table: fetch_log
```

There are **three stacked defects**; fixing only the first still leaves a red test.

### Defect 1 (category b — dead/changed external URL) — CONFIRMED

`data_pipeline/connectors/imf_weo.py:29` hard-codes the April 2025 "Historical WEO
Forecasts Database" file. Verified live with `requests` (same call the code makes):

- Old URL: **404** on both HEAD and GET (reproduces the baseline).
  (A `curl -I` with a browser UA returns Akamai 403 instead — bot filtering is
  UA-dependent, so do not rely on `curl` probes for this host.)
- IMF moved the WEO database to the IMF Data portal: *"As of October 2025, the World
  Economic Outlook database … will be accessible through the IMF Data portal"*
  (`imf.org/en/publications/weo/weo-database/changes`; dataset page
  `data.imf.org/en/datasets/IMF.RES:WEO`). The legacy April-2025 file is still *linked*
  from the old page but the file itself is gone.
- Current entire-dataset file (linked from the IMF dataset page, "October 2026 WEO
  Entire Dataset in Excel"): `https://data.imf.org/-/media/iData/External-Storage/Documents/0FA3DC49A04D446E9D69DBEB29979E1C/en/WEOOct2026all.xlsx`
  — verified **200**, `application/vnd.openxmlformats-officedocument.spreadsheetml.sheet`,
  ≈5.4 MB download, `PK\x03\x04` header (the code's existing validity check). The
  dataset landing page itself returns 403 to `requests`, so the file URL cannot be
  reliably scraped from HTML at runtime; it must be pinned in configuration
  (implemented as the overridable `imf_weo_url` config default — see Q1 decision).

### Defect 2 (category a — code bug) — CONFIRMED, and systemic

`record_fetch` (`metadata_db.py:64-88`) inserts into `fetch_log` without ensuring the
schema exists; only `init_db` (line 10) creates the tables. Reproduced in isolation
on a fresh temp DB: `record_fetch`, `record_source_version`, `record_transform`,
`get_source_info` and `list_all_sources` **all** raise
`OperationalError: no such table: …` before any `init_db`, and leave a stray empty
`.db` file behind.

This is not IMF-specific: in ~30 connectors the *error*-path `record_fetch` precedes
the first `init_db` (which sits on the success path), e.g. `carbon_atlas.py`,
`gapminder.py`, `unido.py`, `ihme_gbd.py`, `hyde.py`, `noaa.py`, `usgs.py`, …
The CLI masks it by calling `init_db` first (`data_pipeline/cli.py`, 10 call sites);
direct API/test callers hit it — `TestIMFWEOConnector` notably does **not** call
`init_db`, unlike its neighbouring Gapminder/UN/UNIDO tests (`test_remaining_connectors.py`
lines 154/178/202). Net effect of the bug: any download failure crashes with a
secondary `OperationalError` instead of returning the intended
`FetchResult(status="error", …)` — the original error is masked and no fetch is logged.

### Defect 3 (category d — test depends on live network; plus a suspect assertion)

The test is already class-marked `@pytest.mark.network` (line 88), but **nothing
deselects network tests by default**: `pyproject.toml:54` `addopts = "-v --tb=short"`
has no `-m` filter, so all **20** `@pytest.mark.network` tests run locally by default
(19 passed this run because this environment has network and those endpoints are up;
1 failed). CI differs: `.github/workflows/ci.yml:65` runs pipeline tests with
`-m "not network"`, and the core job doesn't collect `data_pipeline/tests` at all —
so this failure is invisible in CI today.

Also suspect: line 109 asserts `result.records_fetched == 2`. A real WEO file has
thousands of rows (see Defect 1b below); `== 2` looks copy-pasted from a synthetic-data
test and there is no evidence it ever passed against the real file. It must be
replaced (exact count in a mocked unit test; `> 0` in the live test).

### Discovery that makes a URL-only fix wrong (must be in scope if URL changes)

Downloaded and inspected the current Oct-2026 file in memory (5 sheets):

| Sheet | Shape (header=None) |
|---|---|
| `October 2026 WEO` (cover) | (19, 9) — mostly empty title sheet |
| `Countries` | (8669, 81), header row 0 |
| `Country Groups` | (690, 81), header row 0 |
| `Commodity Prices` | (76, 81), header row 0 |
| `Country Group Composition` | (627, 6), header row 0 |

Current code (`pd.read_excel(..., header=None)`, first sheet only, line 90) would
silently write the **19-row cover sheet** to the raw parquet store and report
19 "records". Just swapping the URL string therefore turns a loud crash into
silent wrong data. Any URL fix must also select the data sheet(s) explicitly and
fix the hard-coded version label `"WEO_Apr2025"` (line 105). Downstream risk is
low: `normalize_imf_weo` and the `imf_weo_parse` chain transform are pass-through
placeholders today.

---

## 3. Failure table

| # | Test / area | Root cause | Category | Proposed fix | Files touched | Risk |
|---|---|---|---|---|---|---|
| 1a | `TestIMFWEOConnector::test_auto_download_works` (live URL) | Hard-coded Apr-2025 `weohistorical.xlsx` URL returns 404 since IMF moved WEO to `data.imf.org` (Oct 2025) | (b) dead external URL | Pin verified Oct-2026 entire-dataset URL; select data sheet(s) instead of first/cover sheet; update version label (derive from vintage, not hard-coded); compute sha256 instead of `""`. Subject to Q1/Q2. | `data_pipeline/connectors/imf_weo.py` | **Medium** — URL contains a per-release GUID segment, will rot again at next Apr/Oct release (live test is the tripwire); dataset semantics change (entire dataset vs historical-forecasts) needs owner nod |
| 1b | Same test, error path | `record_fetch` inserts before `fetch_log` exists on a fresh DB; crash masks the real HTTP error and loses the failure log. Latent in ~30 connectors' error paths; CLI masks it, direct callers don't | (a) code bug | Central fix in `metadata_db.py`: every public function ensures schema first (e.g. shared `_connect()` that mkdirs the parent + `CREATE TABLE IF NOT EXISTS …`, or call `init_db` at entry). Keep `init_db` public API unchanged. Add fresh-DB regression tests for all `record_*`/`get_*` functions. | `data_pipeline/storage/metadata_db.py`, new `data_pipeline/tests/test_metadata_db.py` | **Low** — DDL is idempotent (`IF NOT EXISTS`); success paths already init. Slight per-write overhead, negligible |
| 1c | Same test (design) | Live-network test runs in the default local suite; asserts `records_fetched == 2` which cannot hold for the real file; doesn't call `init_db` | (d) network-dependent test (+ test bug) | Split: mocked offline unit tests (success with synthetic xlsx, 404 error path asserting `FetchResult(status="error")` + fetch-log row and *no exception*, local-file path) run by default; keep one live test behind `@pytest.mark.network` asserting `status == "success"` and `records_fetched > 0`. Use stdlib `monkeypatch`/`unittest.mock` on `requests.get` — no new dependency (repo has no HTTP-mock pattern/library today). | `data_pipeline/tests/test_remaining_connectors.py` | **Low** |
| 2 | 20 `@pytest.mark.network` tests suite-wide | Marked but not excluded by default locally (`addopts` has no `-m`); default run is network-dependent and flaky/offline-hostile. CI pipeline job already excludes them | (d) network-dependent tests | Add `-m "not network"` to `addopts` so bare `pytest` is offline-deterministic (verified interaction in §5). Optionally, later phase: mocked counterparts for the other live tests. Subject to Q5. | `pyproject.toml` (line 54 only) | **Low** — probe-verified (§5) that CLI `-m network` still wins and CI's duplicate `-m "not network"` still works |
| 3 | Environment noise (not failures) | `PytestCacheWarning` (pre-existing `.pytest_cache` perms); Typer/click deprecation warning on py3.14 stack | (c) environment | None required for green suite. Optional: delete stale `.pytest_cache` (git-ignored). Do **not** change dependency pins for these without separate approval. | — | None |

Category key given in the task: (a) code bug, (b) dead/changed external URL/API,
(c) missing dependency/environment, (d) live-network-dependent test. No missing
dependencies were found — the `.venv` (3.14) runs everything else green.

---

## 4. Fix order

Environment first, then code bugs, then flaky-network hygiene — with tests written
first (TDD) so each fix has a red→green demonstration:

0. **Baseline & branch (done).** Branch `agent/fix-failing-tests`; baseline recorded
   above in `/tmp/pytest_baseline.txt`. No dependency or lockfile changes.
1. **Red tests for the `metadata_db` bug.** Add `data_pipeline/tests/test_metadata_db.py`
   calling each `record_*`/`get_*` function on a fresh DB path (no `init_db`) —
   watch them fail with `no such table`, replicating the production symptom in isolation.
2. **Fix `metadata_db.py` (Defect 1b)** centrally so schema creation precedes any
   read/write and parent directories are created. Re-run step 1 tests (green) and the
   IMF error-path scenario.
3. **Mocked IMF unit tests (Defect 1c, red first).** Synthetic-xlsx success test and
   fake-404 error-path test (asserts graceful `FetchResult` + logged row) in
   `test_remaining_connectors.py`, unmarked so they run by default.
4. **IMF connector fix (Defect 1a)** — only after Q1/Q2 are answered: new URL,
   explicit sheet selection (`header=0`, chosen sheet(s)), vintage version label,
   real sha256. Mocked tests from step 3 define the expected contract.
5. **Network-by-default hygiene (row 2).** `addopts` change in `pyproject.toml`;
   rewrite the live IMF test's assertion (`> 0`); verify all three invocation styles (§5).
6. **Full verification (§5)**, then stop and report. *(Historical plan text —
   superseded: implementation was approved and committed per-step on this
   branch; no push/merge was performed. See §8.)*

Explicit non-goals: no core-engine (`pyworldx/`) changes, no Poetry/lockfile changes,
no new mocking library, no GRIP-USGS-PIPELINE access, no `.env` changes.

---

## 5. How to verify (exact commands, in order)

All commands use the venv interpreter per project guidance (not bare `pytest`/`poetry run`):

```bash
# 1) metadata_db regression tests (new file)
.venv/bin/python -m pytest data_pipeline/tests/test_metadata_db.py -q

# 2) IMF mocked unit tests (offline; runs by default after step 5)
.venv/bin/python -m pytest data_pipeline/tests/test_remaining_connectors.py -k IMFWEO -q

# 3) The formerly failing live test, explicitly opted in
.venv/bin/python -m pytest data_pipeline/tests/test_remaining_connectors.py::TestIMFWEOConnector::test_auto_download_works -m network -q

# 4) Default suite (post-change semantics: network deselected, offline-deterministic)
.venv/bin/python -m pytest -q -rf
#    expect: 0 failed, 0 errors, 1 pre-existing skip (sobol), collected = 1211 + new tests − 20 network-deselected

# 5) CI-parity pipeline run (mirrors .github/workflows/ci.yml:65)
.venv/bin/python -m pytest data_pipeline/tests/ -q -m "not network"

# 6) Everything including live network tests, network permitting (final gate)
.venv/bin/python -m pytest -q -rf -m ""
#    expect: 0 failed (the live IMF test now hits the verified data.imf.org URL), 1 skipped

# 7) Lint/typecheck on touched files (note: pyproject mypy overrides ignore data_pipeline.*)
ruff check data_pipeline/storage/metadata_db.py data_pipeline/connectors/imf_weo.py data_pipeline/tests/test_metadata_db.py data_pipeline/tests/test_remaining_connectors.py
# (ruff/mypy are Poetry dev deps and are not installed in the pip venv — see §8)
.venv/bin/python -m pytest --collect-only -q -m network   # sanity: live selection still = 20 (+ any renamed)
```

Pre-verified pytest `-m` behaviour (probe with `-o addopts='-m "not network"'` before
changing anything): addopts alone deselects the 20 network tests (1191/1211);
CLI `-m network` overrides addopts (20 selected); CI's duplicate CLI
`-m "not network"` alongside addopts works (deselects correctly); `-m ""` selects all 1211.

---

## 6. Open questions for the owner (please answer before implementation)

- **Q1 — Dataset semantics (blocks step 4).** The verified replacement is the IMF
  Data portal's *current-vintage entire dataset* (Oct 2026), not the *Historical
  Forecasts* file the connector originally pointed at. Is current-vintage acceptable,
  or do you need historical-forecasts specifically (no working legacy URL was found;
  that becomes a research task), or should auto-download be dropped to local-file-only
  like the manual connectors? Related: pin the GUID URL and accept re-pinning each
  Apr/Oct release (live test catches rot), or invest in resolving it dynamically
  (portal page returns 403 to `requests`; scraping would be fragile)?
- **Q2 — Sheet handling.** Read `Countries` only, concatenate the three data sheets
  (Countries / Country Groups / Commodity Prices) with a sheet-name column, or read
  all sheets? Current downstream code is pass-through, so any choice is low-risk today,
  but it defines the raw parquet shape.
- **Q3 — Version/checksum bookkeeping.** OK to replace hard-coded `"WEO_Apr2025"`
  with a vintage derived from the URL/config, and to store a real sha256 of the
  downloaded bytes (currently always `""`)?
- **Q4 — `metadata_db` fix scope.** Central fix for all `record_*`/`get_*` functions
  (recommended; fixes ~30 connectors' latent error-path crash at once) vs. minimal
  fix only in `imf_weo.py`'s error handler? Central changes a shared module's
  contract from "caller must `init_db` first" to "safe on a fresh path" — any
  downstream caller depending on the old strictness?
- **Q5 — Network tests by default.** Add `-m "not network"` to `addopts`
  (recommended; probe-verified compatible with CI and with `-m network` opt-in),
  or keep `addopts` unchanged and just document the `-m "not network"` command?
  And: mock counterparts now only for IMF (this plan), or also for the other 19
  live network tests in the same pass (larger scope)?
- **Q6 — Live-test CI coverage.** CI's pipeline job excludes network tests entirely,
  so future URL rot (like this one) is invisible in CI. Want a scheduled/nightly
  `-m network` job, or is local/manual live runs sufficient?
- **Q7 — The `records_fetched == 2` assertion.** Was it ever true against the real
  file? Plan assumes it was a copy-paste error and replaces it with `> 0` (live) /
  exact synthetic count (mocked). Confirm.
- **Q8 — This plan file.** `PLAN_FIX_TESTS.md` matches `.gitignore`'s `/*.md` rule,
  so it is currently ignored/untracked. Force-add it when committing, or leave it
  local-only?

---

## 7. Follow-up work (out of scope for this branch, per Q5/Q6)

> Superseded by §14: the counterparts and scheduled job listed here were
> implemented in the follow-up branch; this section is the original list.

Mocked offline counterparts + periodic live runs for the other 19 `@pytest.mark.network`
tests (IMF WEO is the only connector dual-covered by mocked unit tests here):

- `data_pipeline/tests/test_connectors.py::TestConnectorDataFlow`: `test_world_bank_data_written_and_readable`, `test_noaa_data_written_and_readable`, `test_gcp_data_written_and_readable`, `test_fred_data_written_and_readable`
- `data_pipeline/tests/test_edgar.py::TestEDGARConnector`: `test_fetch_co2`, `test_unknown_gas_returns_error`
- `data_pipeline/tests/test_ihme_hmd_gapminder.py`: `TestIHMEGBDConnector::test_fetch_dalys`, `::test_unknown_indicator_returns_error`, `TestHMDConnector::test_fetch_life_expectancy`, `TestGapminderConnector::test_fetch_population`
- `data_pipeline/tests/test_owid.py::TestOwidSearch`: `test_search_returns_results`, `test_search_has_parquet_url`, `test_search_keys`
- `data_pipeline/tests/test_remaining_connectors.py`: `TestGapminderConnector::test_auto_fetch_works`, `TestUNPopulationConnector::test_auto_fetch_works`, `TestUNIDOConnector::test_auto_fetch_works`
- `data_pipeline/tests/test_remaining_connectors_final.py::TestManualConnectors`: `test_berkeley_earth_skipped`, `test_climate_watch_skipped`, `test_un_comtrade_skipped`

Also follow-up: a scheduled CI job running `-m network` (Q6) to catch future
external-URL rot (the next WEO release will require re-pinning `IMF_WEO_URL` /
the `imf_weo_url` config default).

---

*Historical stop point (plan stage): implementation waited for owner approval.
Superseded — approved and implemented; see "Approved decisions" at the top and
the implementation record in §8 (plus the post-review hardening summarized
in §9).*

---

## 8. Implementation record (branch `agent/fix-failing-tests`, not pushed/merged)

One commit per fix-order step; full suite run after each step (`.venv/bin/python -m pytest -q -rf`):

| Commit | Step | Full-suite result at that commit |
|---|---|---|
| `d25d53b` | docs: plan to `docs/plans/` with approved decisions (Q8) | 1 failed (pre-existing IMF live), 1209 passed, 1 skipped |
| `a4654f5` | test: `metadata_db` fresh-DB tests (red, Q4) | 8 failed (7 new red + IMF live), 1211 passed, 1 skipped |
| `9895f43` | fix: `metadata_db` shared ensure-init `_connect` | 1 failed (IMF live), 1218 passed, 1 skipped |
| `fbd910d` | test: mocked offline IMF WEO tests (red) | 7 failed (6 new red + IMF live), 1218 passed, 1 skipped |
| `eadab59` | fix: IMF connector configurable URL, sheets by name, derived vintage, sha256, mixed-column stringify | 1 failed (stale live `== 2`), 1224 passed, 1 skipped |
| `384eeaf` | test: `-m "not network"` in `addopts`, live assertion `> 0` (Q5/Q7) | **0 failed — 1205 passed, 1 skipped, 20 deselected** (59 s) |

Final verification (step 6):

```bash
.venv/bin/python -m pytest data_pipeline/tests/ -q -m "not network"  # CI parity: 310 passed, 20 deselected
.venv/bin/python -m pytest -q -rf -m ""                              # incl. live: 1225 passed, 1 skipped, 0 failed
.venv/bin/python -m pytest data_pipeline/tests/test_remaining_connectors.py::TestIMFWEOConnector::test_auto_download_works -m network -q  # 1 passed (9432 records, WEO_Oct2026)
```

Notes: ruff/mypy are not installed in the pip venv (Poetry dev deps only; not
installed here to avoid dependency changes), so lint/typecheck must run via the
normal Poetry/CI environment. Follow-ups are listed in §7 (mock the other 19
live tests; scheduled `-m network` CI tripwire — the `imf_weo_url` config
default will need re-pinning at the next Apr/Oct WEO release).

---

## 9. Post-review hardening (independent subagent review, approve-with-fixes)

Review findings F1–F11 (1 major, 6 minor, 4 nit; no blockers) were all addressed:

- `7cd6a62` — `metadata_db` connections closed on every path incl. setup
  failure; fresh-DB tests now assert persisted rows (F5/F7); annotations (F10).
- `4781bbf` — presence-based `imf_weo_url` precedence: explicit `""`/`None`
  beats env and reliably disables; empty env disables (F2).
- `d7a5380` — missing/empty data sheet is a clear logged error, not silent
  partial success (F1); best-effort error logging, `is_file()` local guard,
  storage-failure guard (F3); scalar-safe mixed-column stringify (F4);
  vintage separators/any-month + `WEO_unknown` provenance note (F8).
- `afdb06e` — branch tests for Timeout / no-response HTTPError / corrupt-PK /
  only-cover / vintage-fallback / unknown-vintage note; stronger 404,
  non-Excel, checksum, and mixed-column assertions; 100-char lines (F6/F7/F9/F10).
- This commit — stale plan wording cleaned up (F11).

Verification after hardening: default suite **1217 passed, 1 skipped,
20 deselected, 0 failed**; including-network gate re-run at the end of the
hardening pass (see branch tip). Still not pushed/merged.

---

## 10. Second-review record (two independent subagents, approve-with-fixes ×2)

Both reviewers: no blockers; all Q1–Q8 requirements pass. Fixes applied in
the commits listed below (finding labels R1/R2 = reviewer 1 correctness /
reviewer 2 requirements; F1–F11 in earlier commit messages refer to the
first review round: F1 partial sheets, F2 config precedence, F3 raising
error paths, F4 stringify fragility, F5 connection leaks, F6 missing branch
tests, F7 weak assertions, F8 vintage regex, F9 line length, F10 annotations,
F11 stale docs — defined here because that review was out-of-repo. The
hardening commits bundled fix+tests; only the original two fixes (metadata,
IMF) have red-first history, as noted by reviewer 2.)

- `52f962a` — `metadata_db` accepts str paths; corrupt-DB read tests (R1-M5/M10).
- `61b218e` — explicit URL whitespace stripped in config (R1-N2).
- `090657c` — header-label str normalisation (R1-Major1), sentinel/reserved
  validation, positional stringify, concat all-NA handling (R1-M6/M8).
  *Correction in `0d2076f`: its "identical column sets" requirement was wrong
  for the live file (`METHODOLOGY.ID` vs `METHODOLOGY`); divergent sets now
  union with nulls, sentinel check retained.*
- `9921c17` — atomic parquet publish: temp-write → metadata → rename,
  prior parquet preserved on storage failure; corrupt-DB/write-failure
  tests pin the F3 branches (R1-Major2, R2-Major1b/d).
- `ca7b6d5` — explicit bad `local_file` is a local error (no network
  fallthrough), unreadable-local test, fetch duration threaded (R2-Minor1,
  R1-Minor4/N3); vintage match scoped to final URL segment with separator
  variants + WEO-title sheet fallback (R1-Minor3, R2-Minor2/Major1a).
- `2114721` — streamed 100 MB-capped download, http(s) scheme check,
  userinfo stripped from logged/recorded URLs, status via `getattr`,
  checksum always recomputed (R1-Minor9/N1/N4).
- `0d2076f` — consistent fetch-log assertions, live test reads parquet
  back (per-sheet counts, checksum/version vs DB) (R2-Minor3, R1-Minor10).

Coverage note (R2-Major1): the four previously untested hardening branches
(abbreviated sheet-title vintage, error-log swallow, local-read OSError,
storage-failure return) are now pinned by named tests, listed above.
A formal coverage percentage was **not** measured: `coverage`/`pytest-cov`
are not installed in the pip venv and CI has no coverage step, so the
`.coverage-thresholds.json` gate remains unenforced locally — deciding
whether to run it in the Poetry environment or amend the thresholds is
left as an owner follow-up (not silently lowered here).

Final verification after this pass: default suite **1231 passed, 1 skipped,
20 deselected, 0 failed** (1252 collected); including live network tests
**1251 passed, 1 skipped, 0 failed**. Count wording fixed: 1252 collected =
1232 selected + 20 deselected in the default run (§5's earlier formula
conflated collected/selected). Note: IMF's portal intermittently returns
403 under repeated fetches (observed during review) — live tests can flake
externally; the mocked suite is unaffected. Still not pushed/merged.

---

## 11. Round-3 review + lint + coverage (steps 1–3 of the follow-up sequence)

Push/PR (step 1) is blocked on GitHub auth in the agent environment (HTTPS
has no credentials, `gh` is logged out, both SSH keys are deploy keys scoped
to other repos); the branch is ready and a PR-body draft is maintained
outside the repo. Lint/typecheck (step 2, commit `cf00efe`): ruff E/F/I
clean on touched files and `mypy pyworldx/` (exact CI command) clean, using
venv-installed ruff 0.17.7 / mypy 2.4.1 — pinned CI versions (ruff 0.3.7,
mypy 1.20.0 per `poetry.lock`) not re-verified; new broad-except guards are
deliberate (BLE001/S110 under latest ruff only), and mypy coverage of
`data_pipeline/*` is vacuous by project override.

Round-3 findings (two reviewers, approve-with-fixes, no blockers) fixed in:
`7a79911` metadata str-paths/`:memory:`/delete API + config bytes;
`c986251` publish compensation (snapshot/backup/restore), UUID temps,
BaseException-safe cleanup, dotfile exclusion in parquet listing;
`7120b85` duplicate-header detection, post-concat sentinel check, no
reindex (bool preservation), duration threading, workbook close;
`ca7b6d5` explicit-local-file errors, segment-scoped vintage;
`2114721` streamed capped download, scheme check, userinfo scrubbing
incl. exception text; `d4dd2c6` vintage match iteration, response close;
`97ed27d`+`7a9f44b` test fidelity (multi-chunk/empty/mid-stream fakes,
close tracking, root-skip, live sheet-set equality, log assertions).

Coverage (step 3): measured with coverage.py 7.18 (venv-only), branch=True,
offline default suite, custom rcfile sourcing only the touched modules:
`config.py`, `imf_weo.py`, `metadata_db.py`, `parquet_store.py` are each
**100% lines and branches** (423 statements, 138 branches, 0 missed).
The repo-wide `.coverage-thresholds.json` gate (100% over `source =
pyworldx`, `blockPRCreation: true`) is **not** claimed as met: it was not
measured here and pre-existing gaps outside this branch remain — measuring
repo-wide, adding a CI coverage step, or amending the thresholds is left
as an explicit owner decision (thresholds file unchanged by this branch).

---

## 12. Final review round (approve-with-fixes; coverage claim reproduced)

The final reviewer reproduced every headline claim exactly (default suite
1259 passed at that tip, touched-module coverage 423/138 = 100%, ruff
E/F/I clean, mypy clean) and found one major: the `BaseException` handler
deleted the publish backup after a post-rename interrupt, leaving FS/DB
mismatched. All findings fixed:

- `46ab908` — `BaseException` compensation mirrors `Exception` (restore
  prior parquet + DB row, then re-raise); strict bool-dtype test.
- `2ebbcdb` — post-concat no-data-columns check, per-sheet all-null
  sentinel check, positional vintage candidates with bounded WEO token.
- `18c3b89` — bytes/non-string URL handling (fetch + config decode
  guard), stat-before-read local size cap, aligned-side dotfile
  exclusion, processing moved outside the streaming try.
- `e515f24` — removed the now-unreachable post-concat sentinel check
  (per-sheet all-null check supersedes it); coverage restored to
  **100% lines+branches on all four touched modules** (442 statements,
  144 branches, offline default suite, coverage.py 7.18).

Final state: default suite **1263 passed, 1 skipped, 20 deselected**
(1284 collected). Latest including-network run: 1282 passed, 1 failed —
the sole failure is the live IMF test receiving HTTP 403 (IMF portal
rate-limiting after repeated fetches; the connector's error path behaved
correctly). The same live test passed in the earlier 1251-passed
including-network run and at `0d2076f`. Push/PR remains auth-blocked in
the agent environment (see §11); thresholds file unchanged.

---

## 13. Follow-up sequence on `agent/coverage-network-followups`

PR #5 merged (merge commit `0664246`); this section records the follow-up
work delegated afterwards ("start from the top, take everything you can
do"), with a reviewer subagent after each big task.

### Task 1 — coverage gate measured and made enforceable

Repo-wide measurement (offline default suite, Python 3.14 venv,
`source = pyworldx` per `.coveragerc`, 4761 statements):

| Metric | Measured | Previous threshold | Ratchet floor adopted |
|---|---:|---:|---:|
| Lines | 91.72% (4367/4761) | 100 | 90 |
| Branches | 79.26% (894/1128) | 100 | 78 |
| Functions (executed) | 86.63% (350/404) | 100 | 85 |
| Statements | 91.72% | 100 | 90 |
| Combined (coverage.py) | 89.34% | — (CI fail-under 88) | 88 |

The flat 100% thresholds were unenforceable fiction: no CI coverage step
existed, `coverage`/`pytest-cov` were not dependencies, and measured
pyworldx coverage is ~92% lines with pre-existing gaps (e.g.
`validation/sector_tests.py` 50.85% lines, several 0% stub modules).
Rather than silently leaving a "blocking" gate that cannot pass, the
thresholds are now ratchet floors at the measured baseline (minus a
small margin for environment variance), enforced by the new
`.github/workflows/coverage.yml` job (PR + manual; py3.12, pipeline
extras, branch coverage, XML artifact, `--fail-under=88` combined).
Raise the floors as coverage improves. Touched `data_pipeline` modules
remain at 100% lines+branches (§12). Threshold changes are confined to
`.coverage-thresholds.json` + the new workflow; no dependency pins were
added (`coverage` is installed ad-hoc in CI only, as in the local venv).

Reviewer corrections applied to this task: `coverage` must be installed
into the Poetry venv in CI (`poetry run pip install`, since Poetry venvs
are isolated — a system-pip install is invisible to `poetry run` and the
job would never measure); per-metric floors are enforced by
`scripts/check_coverage.py` (parses `coverage json`, checks lines,
statements, branches, functions and combined against
`.coverage-thresholds.json`) wired as the workflow gate, replacing the
combined-only `--fail-under`. The functions metric counts named
functions (excluding the `''` module pseudo-function) with non-empty
`executed_lines`, methods and zero-statement defs included in the
denominator. `CLAUDE.md`'s stale flat-100% claim now points at the
ratchet floors. The workflow also runs on push to `main`, always
uploads its XML/summary diagnostics, and a py3.12 dispatch run should
confirm the numbers in the CI environment (margin to each floor is
~1.3–1.7 points). Making the coverage job a *required* status check
(branch protection) remains an owner repo-settings step; the threshold
amendment itself was made under the delegated follow-up instruction
and should be confirmed on the PR.

### Coverage-gap batches (2026-12-18)

Implemented `docs/plans/PLAN_COVERAGE_GAPS.md` steps 1–5 and 7 on
`agent/coverage-gaps` (step 6 `scenarios/runner.py` tests deferred to
the scenarios execution plan, which owns the runner wiring). Baseline
1414 passed / 1 skipped / 20 deselected → **1488 passed, 1 skipped,
20 deselected**; metric movement (offline default suite, Python 3.14):

| Metric | 2026-12-15 baseline | 2026-12-18 after batches |
|---|---:|---:|
| Lines/statements | 91.72% (4367/4761) | 96.21% (4547/4726) |
| Branches | 79.26% (894/1128) | 88.65% (1000/1128) |
| Functions | 86.63% (350/404) | 93.16% (368/395) |
| Combined | 89.34% | 94.76% |

Deleted dead `pyworldx/core/state.py` (28 statements, 9 functions) per
the scenarios step-1 deletion decision (gate on main; finalized audit
appendix on `agent/next-batch`), and added tests for the six re-export
shims, `Quantity` error branches, integrator/Euler edge steps,
`RunContext`/Protocol stubs (docstring-only stubs remove unreachable
coverage arcs), validation sector/regression harnesses,
normalization/interpolation/units, report builders, and uncertainty
decomposition/formatting — every listed module is now 100%
lines+branches. Floors in `.coverage-thresholds.json` raised from
90/78/85/88 to lines/statements 95, branches 88, functions 90, combined
93 (restated targets). Local py3.14
`coverage run --branch -m pytest && coverage json && python
scripts/check_coverage.py` passes; py3.12 CI verification through
`coverage.yml` remains pending owner push/workflow dispatch.

## 14. Offline counterparts for the 19 live tests + scheduled network tripwire

Task 2 (`fb5abfe`, `7c06b61`, `389b43b`): new
`data_pipeline/tests/test_connectors_offline.py` (27 tests) gives every
live `@pytest.mark.network` test an offline counterpart (20 total incl.
the pre-existing IMF unit tests). The first reviewer pass found several
fakes used fictional shapes that hid real production bugs; fakes now use
verified real shapes (checked against the live endpoints) and production
was fixed to match:

- IHME/HMD: parallel OWID arrays + entity-ID→name mapping via
  `.metadata.json` (was grid arithmetic mapping everything to entity 0).
- EDGAR: real multi-sheet workbook detection (TOTALS BY COUNTRY,
  header row 9) instead of first-sheet citation ingestion; empty/bad
  zip paths now log fetch errors.
- GCP: real `ISO 3166-1 alpha-3` header candidate (was all `UNK`).
- Comtrade: real `{data: [...]}` envelope (was always `skipped`).
- FRED: duplicate second request removed (test pins one call + params);
  per-series `fetch_all` pinned for FRED and World Bank.
- Gapminder/UNIDO: `year` coerced numeric after rename.

Task 3 (this commit): `.github/workflows/network-tests.yml` runs the
live suite weekly (Mon 06:00 UTC) and on manual dispatch — a tripwire
for external URL/API rot (next WEO re-pin ~April 2027), not a PR gate.
Local verification: `pytest -m network` = **20 passed** (IMF 403
cooldown had cleared). Default suite after both tasks: **1295 passed,
1 skipped, 20 deselected**. Remaining follow-ups from §7 are now only
the WEO re-pin itself (config/env, at release time) and the coverage
required-check/branch-protection settings noted in §13.

---
