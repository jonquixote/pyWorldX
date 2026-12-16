# Runbook: IMF WEO URL re-pin

The IMF Data portal re-pins its WEO entire-dataset download URL (a GUID
media link) at each April/October release. The pinned URL is
configuration, not connector logic: `PipelineConfig.imf_weo_url` in
`data_pipeline/config.py`, overridable via the `IMF_WEO_URL`
environment variable. This runbook is the procedure for when the pin
goes stale. (Next expected re-pin: the April 2027 release, roughly.)

## 1. Detect

- **Weekly tripwire (primary signal):** the scheduled
  `Network Tests (scheduled)` GitHub Actions workflow
  (`.github/workflows/network-tests.yml`) runs
  `pytest -m network -q` every Monday 06:00 UTC (and on manual
  dispatch). A failure naming `imf_weo`
  (`TestIMFWEOConnector::test_auto_download_works` in
  `data_pipeline/tests/test_remaining_connectors.py`) is the re-pin
  alarm. The workflow does not run on pull requests and does not
  gate merges, so **somebody must watch it**: repo watchers receive
  failure mail for scheduled-workflow failures, and the maintainer
  on duty should check Actions → *Network Tests (scheduled)*. (An
  automatic issue-creation step on failure is a possible follow-up;
  it is not implemented.)
- **Release calendar (secondary signal):** new WEO vintages land
  mid-April and mid-October. If a release has landed and the pin
  still names the previous vintage, re-pin proactively rather than
  waiting for the tripwire — the old GUID URL eventually 404s.
- A logged `HTTP 404` for the pinned URL in the fetch result /
  `fetch_log` is the classic stale-pin symptom. A `403`, by contrast,
  is not retried by the connector (portal rate-limiting; see
  `docs/plans/PLAN_EXTERNAL_FRAGILITY.md` item 1) — re-run the
  workflow manually once before assuming the URL is stale.

## 2. Find the new URL

1. Open the IMF Data portal WEO dataset page,
   `https://data.imf.org/en/datasets/IMF.RES:WEO`.
2. Take the **"WEO Entire Dataset in Excel"** download link — that
   media URL (containing the new GUID and the new vintage filename,
   e.g. `WEOApr2027all.xlsx`) is the new pin.

Reported experience (not verified from automated probes): the
landing page itself 403s to a plain `requests` fetch, so read the
link with a browser, or with `curl -A` (a browser user-agent), and
copy the target URL of the download link rather than scraping the
page programmatically.

## 3. Update the pin

Two equivalent places, in order of preference depending on
deployment:

- **Server deployments (preferred):** set `IMF_WEO_URL` to the new
  URL in the deployment environment (e.g. the server's env file /
  process environment).
- **Repo default:** update the `imf_weo_url` default in
  `data_pipeline/config.py` (line with the
  `https://data.imf.org/-/media/...` URL) and commit it, so fresh
  clones and the scheduled tripwire use the new pin.

> **Footgun — empty `IMF_WEO_URL` disables the download.**
> Precedence is presence-based, not falsiness-based: an
> empty/whitespace `IMF_WEO_URL` env var *disables* the WEO download
> by design (the connector then errors with "download URL is not
> configured"), and an explicit empty/`None` `imf_weo_url` config
> value likewise beats both the env var and the default. Never set
> `IMF_WEO_URL=` (empty) in a production env file expecting it to
> mean "use the default" — it does not. Values are stripped of
> surrounding whitespace.

Do not hard-code the release URL anywhere else (the connector
module deliberately contains no release URL), and do not paste
credentials/userinfo into the URL — it is a public media link, and
the connector logs a scrubbed form of it.

## 4. Verify

Run the live test (requires network):

```bash
PYTHONPATH=$PWD .venv/bin/python -m pytest -m network -k IMFWEO -v
# or, in CI: the scheduled workflow's next run
```

(`.venv` per your environment; the test class is
`TestIMFWEOConnector` in `data_pipeline/tests/test_remaining_connectors.py`.)

The live test asserts all of the following — treat any failure as
"pin or workbook shape changed", not as a flake to ignore:

- fetch status is `success` and `records_fetched > 0`;
- `checksum_sha256` is present and length 64 (a sha256 hexdigest in practice);
- `source_version` is derived from the filename vintage
  (`WEO_<Mon><Year>`, e.g. `WEO_Apr2027`) — specifically it starts
  with `WEO_` and is **not** `WEO_unknown`;
- the raw parquet read back via `read_raw("imf_weo", ...)` has
  exactly `records_fetched` rows;
- the exact sheet set `{Countries, Country Groups, Commodity Prices}`
  is present in the read-back parquet, each with > 0 rows;
- the metadata DB record for `imf` matches: same version label and
  same sha256 checksum as the fetch result.

Update these expectations only if the workbook's sheet names or
structure actually changed in the new release (check the new file
directly before changing the test).

## 5. Record

Append a row to the changelog table below with the vintage, the
full new URL, and the date of the re-pin, in the same change that
updates the pin (config default and/or deployment env note). This
table is the audit trail of which pin served which vintage.

## Changelog

| Date | Vintage | URL |
|---|---|---|
| 2026-12-15 (recorded; pin pre-existing) | `WEO_Oct2026` | `https://data.imf.org/-/media/iData/External-Storage/Documents/0FA3DC49A04D446E9D69DBEB29979E1C/en/WEOOct2026all.xlsx` |
