"""Tests for ``fetch_with_cache`` retry/backoff (PLAN_EXTERNAL_FRAGILITY item 1).

All tests are offline: ``requests.get`` is faked and ``sleep``/``rng`` are
injected so backoff assertions are deterministic and never wall-clock based.
"""

from __future__ import annotations

import hashlib
import random
from pathlib import Path
from typing import Any

import pytest
import requests

from data_pipeline.storage.cache import fetch_with_cache, scrub_secrets


class _FakeResponse:
    def __init__(
        self,
        content: bytes = b"ok",
        status_code: int = 200,
        headers: dict[str, str] | None = None,
    ) -> None:
        self._content = content
        self.status_code = status_code
        self.headers = headers or {}
        self.closed = False
        self.close_count = 0

    def close(self) -> None:
        self.closed = True
        self.close_count += 1

    @property
    def content(self) -> bytes:
        return self._content

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            raise requests.HTTPError(
                f"{self.status_code} error", response=self
            )


class _ChunkedThenOkResponse(_FakeResponse):
    """First ``.content`` access fails mid-body; later access succeeds."""

    def __init__(self, content: bytes = b"recovered") -> None:
        super().__init__(content=content)
        self.content_calls = 0

    @property
    def content(self) -> bytes:  # type: ignore[override]
        self.content_calls += 1
        if self.content_calls == 1:
            raise requests.exceptions.ChunkedEncodingError("chunked dropped")
        return self._content


def _recording_sleep() -> tuple[list[float], Any]:
    sleeps: list[float] = []

    def fake_sleep(seconds: float) -> None:
        sleeps.append(seconds)

    return sleeps, fake_sleep


def _http_error(status: int, headers: dict[str, str] | None = None) -> _FakeResponse:
    return _FakeResponse(status_code=status, headers=headers)


class TestFetchWithCacheRetry:
    def test_success_first_try_no_sleep(self, tmp_path: Path, monkeypatch) -> None:
        calls = 0

        def fake_get(url: str, **kwargs: object) -> _FakeResponse:
            nonlocal calls
            calls += 1
            return _FakeResponse(b"hello")

        monkeypatch.setattr("data_pipeline.storage.cache.requests.get", fake_get)
        sleeps, fake_sleep = _recording_sleep()
        content, digest, hit = fetch_with_cache(
            "https://example.test/x", tmp_path / "cache", "src1",
            sleep=fake_sleep, rng=random.Random(0),
        )
        assert (content, hit) == (b"hello", False)
        assert digest == hashlib.sha256(b"hello").hexdigest()
        assert calls == 1
        assert sleeps == []
        assert (tmp_path / "cache" / "src1.cache").read_bytes() == b"hello"

    def test_failed_attempt_responses_are_closed(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        made: list[_FakeResponse] = []

        def fake_get(url: str, **kwargs: object) -> _FakeResponse:
            resp = _http_error(503) if not made else _FakeResponse(b"ok")
            made.append(resp)
            return resp

        monkeypatch.setattr("data_pipeline.storage.cache.requests.get", fake_get)
        sleeps, fake_sleep = _recording_sleep()
        fetch_with_cache(
            "https://example.test/x", tmp_path / "cache", "src-close",
            sleep=fake_sleep, rng=random.Random(0),
        )
        assert [r.closed for r in made] == [True, True]

    def test_connection_error_with_403_response_not_retried(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        calls = 0

        def fake_get(url: str, **kwargs: object) -> _FakeResponse:
            nonlocal calls
            calls += 1
            err = requests.ConnectionError("forbidden-ish")
            err.response = _http_error(403)  # type: ignore[attr-defined]
            raise err

        monkeypatch.setattr("data_pipeline.storage.cache.requests.get", fake_get)
        sleeps, fake_sleep = _recording_sleep()
        with pytest.raises(requests.ConnectionError):
            fetch_with_cache(
                "https://example.test/x", tmp_path / "cache", "src-403conn",
                sleep=fake_sleep, rng=random.Random(0),
            )
        assert calls == 1
        assert sleeps == []

    def test_value_error_with_503_response_not_retried(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        # A ValueError carrying a 503 response: status must not grant retry.
        def fake_get_value_error(url: str, **kwargs: object) -> _FakeResponse:
            err = ValueError("weird")
            err.response = _http_error(503)  # type: ignore[attr-defined]
            raise err

        monkeypatch.setattr(
            "data_pipeline.storage.cache.requests.get", fake_get_value_error
        )
        sleeps, fake_sleep = _recording_sleep()
        with pytest.raises(ValueError):
            fetch_with_cache(
                "https://example.test/x", tmp_path / "cache", "src-verr",
                sleep=fake_sleep, rng=random.Random(0),
            )
        assert sleeps == []

    def test_retry_after_then_backoff_rng_sequence(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        # Retry-After path consumes no RNG draw: the following backoff
        # uses the FIRST draw of Random(0).
        responses = iter([
            _http_error(503, headers={"Retry-After": "7"}),
            _http_error(503),
            _FakeResponse(b"ok"),
        ])
        monkeypatch.setattr(
            "data_pipeline.storage.cache.requests.get",
            lambda url, **kwargs: next(responses),
        )
        sleeps, fake_sleep = _recording_sleep()
        fetch_with_cache(
            "https://example.test/x", tmp_path / "cache", "src-raseq",
            sleep=fake_sleep, rng=random.Random(0),
        )
        expected_second = 2.0 * random.Random(0).uniform(0.5, 1.5)
        assert sleeps == [7.0, expected_second]

    def test_distinct_error_response_is_closed_once(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        other = _FakeResponse(status_code=404)

        class _Resp(_FakeResponse):
            def raise_for_status(self) -> None:
                raise requests.HTTPError("404", response=other)

        main_resp = _Resp(status_code=404)
        monkeypatch.setattr(
            "data_pipeline.storage.cache.requests.get",
            lambda url, **kwargs: main_resp,
        )
        sleeps, fake_sleep = _recording_sleep()
        with pytest.raises(requests.HTTPError):
            fetch_with_cache(
                "https://example.test/x", tmp_path / "cache", "src-distinct",
                sleep=fake_sleep, rng=random.Random(0),
            )
        assert main_resp.close_count == 1
        assert other.close_count == 1

    def test_meta_url_is_scrubbed(self, tmp_path: Path, monkeypatch) -> None:
        monkeypatch.setattr(
            "data_pipeline.storage.cache.requests.get",
            lambda url, **kwargs: _FakeResponse(b"ok"),
        )
        sleeps, fake_sleep = _recording_sleep()
        fetch_with_cache(
            "https://example.test/x?api_key=METASECRET",
            tmp_path / "cache", "src-meta",
            sleep=fake_sleep, rng=random.Random(0),
        )
        meta = (tmp_path / "cache" / "src-meta.meta").read_text()
        assert "METASECRET" not in meta
        assert "api_key=REDACTED" in meta

    def test_success_after_transient_failures(self, tmp_path: Path, monkeypatch) -> None:
        calls = 0

        def fake_get(url: str, **kwargs: object) -> _FakeResponse:
            nonlocal calls
            calls += 1
            if calls == 1:
                raise requests.ConnectionError("connection reset")
            if calls == 2:
                return _http_error(503)
            return _FakeResponse(b"recovered")

        monkeypatch.setattr("data_pipeline.storage.cache.requests.get", fake_get)
        sleeps, fake_sleep = _recording_sleep()
        content, _digest, hit = fetch_with_cache(
            "https://example.test/x", tmp_path / "cache", "src2",
            sleep=fake_sleep, rng=random.Random(0),
        )
        assert (content, hit) == (b"recovered", False)
        assert calls == 3
        assert len(sleeps) == 2
        assert (tmp_path / "cache" / "src2.cache").read_bytes() == b"recovered"

    def test_timeout_is_retried(self, tmp_path: Path, monkeypatch) -> None:
        calls = 0

        def fake_get(url: str, **kwargs: object) -> _FakeResponse:
            nonlocal calls
            calls += 1
            if calls == 1:
                raise requests.Timeout("timed out")
            return _FakeResponse(b"after-timeout")

        monkeypatch.setattr("data_pipeline.storage.cache.requests.get", fake_get)
        sleeps, fake_sleep = _recording_sleep()
        content, _, _ = fetch_with_cache(
            "https://example.test/x", tmp_path / "cache", "src3",
            sleep=fake_sleep, rng=random.Random(0),
        )
        assert content == b"after-timeout"
        assert calls == 2 and len(sleeps) == 1

    @pytest.mark.parametrize("status", [403, 404, 400, 401])
    def test_other_4xx_not_retried(
        self, tmp_path: Path, monkeypatch, status: int
    ) -> None:
        calls = 0

        def fake_get(url: str, **kwargs: object) -> _FakeResponse:
            nonlocal calls
            calls += 1
            return _http_error(status)

        monkeypatch.setattr("data_pipeline.storage.cache.requests.get", fake_get)
        sleeps, fake_sleep = _recording_sleep()
        with pytest.raises(requests.HTTPError):
            fetch_with_cache(
                "https://example.test/x", tmp_path / "cache", f"s{status}",
                sleep=fake_sleep, rng=random.Random(0),
            )
        assert calls == 1
        assert sleeps == []

    def test_exhaustion_raises_and_writes_no_cache(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        calls = 0

        def fake_get(url: str, **kwargs: object) -> None:
            nonlocal calls
            calls += 1
            raise requests.ConnectionError("still down")

        monkeypatch.setattr("data_pipeline.storage.cache.requests.get", fake_get)
        sleeps, fake_sleep = _recording_sleep()
        with pytest.raises(requests.ConnectionError):
            fetch_with_cache(
                "https://example.test/x", tmp_path / "cache", "down",
                sleep=fake_sleep, rng=random.Random(0),
            )
        assert calls == 3  # default max_attempts = 3 total tries
        assert len(sleeps) == 2
        assert not (tmp_path / "cache" / "down.cache").exists()
        assert not (tmp_path / "cache" / "down.meta").exists()

    def test_max_attempts_one_disables_retry(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        calls = 0

        def fake_get(url: str, **kwargs: object) -> None:
            nonlocal calls
            calls += 1
            raise requests.ConnectionError("down")

        monkeypatch.setattr("data_pipeline.storage.cache.requests.get", fake_get)
        sleeps, fake_sleep = _recording_sleep()
        with pytest.raises(requests.ConnectionError):
            fetch_with_cache(
                "https://example.test/x", tmp_path / "cache", "one",
                max_attempts=1, sleep=fake_sleep, rng=random.Random(0),
            )
        assert calls == 1 and sleeps == []

    def test_retry_after_delta_seconds_honoured(self, tmp_path: Path, monkeypatch) -> None:
        calls = 0

        def fake_get(url: str, **kwargs: object) -> _FakeResponse:
            nonlocal calls
            calls += 1
            if calls == 1:
                return _http_error(429, headers={"Retry-After": "7"})
            return _FakeResponse(b"ok-after-429")

        monkeypatch.setattr("data_pipeline.storage.cache.requests.get", fake_get)
        sleeps, fake_sleep = _recording_sleep()
        content, _, _ = fetch_with_cache(
            "https://example.test/x", tmp_path / "cache", "ra",
            sleep=fake_sleep, rng=random.Random(0),
        )
        assert content == b"ok-after-429"
        assert calls == 2
        assert sleeps == [7.0]

    def test_retry_after_capped_at_60_seconds(self, tmp_path: Path, monkeypatch) -> None:
        calls = 0

        def fake_get(url: str, **kwargs: object) -> _FakeResponse:
            nonlocal calls
            calls += 1
            if calls == 1:
                return _http_error(503, headers={"Retry-After": "120"})
            return _FakeResponse(b"ok")

        monkeypatch.setattr("data_pipeline.storage.cache.requests.get", fake_get)
        sleeps, fake_sleep = _recording_sleep()
        fetch_with_cache(
            "https://example.test/x", tmp_path / "cache", "racap",
            sleep=fake_sleep, rng=random.Random(0),
        )
        assert sleeps == [60.0]

    def test_retry_after_http_date_falls_back_to_backoff(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        calls = 0

        def fake_get(url: str, **kwargs: object) -> _FakeResponse:
            nonlocal calls
            calls += 1
            if calls == 1:
                return _http_error(
                    503,
                    headers={"Retry-After": "Wed, 21 Oct 2099 07:28:00 GMT"},
                )
            return _FakeResponse(b"ok")

        monkeypatch.setattr("data_pipeline.storage.cache.requests.get", fake_get)
        sleeps, fake_sleep = _recording_sleep()
        fetch_with_cache(
            "https://example.test/x", tmp_path / "cache", "radate",
            base_delay=1.0, sleep=fake_sleep, rng=random.Random(0),
        )
        expected_jitter = random.Random(0).uniform(0.5, 1.5)
        assert sleeps == [expected_jitter]  # 1.0 * 2**0 * jitter

    def test_deterministic_jitter_via_seeded_rng(self, tmp_path: Path, monkeypatch) -> None:
        calls = 0

        def fake_get(url: str, **kwargs: object) -> _FakeResponse:
            nonlocal calls
            calls += 1
            if calls <= 2:
                raise requests.ConnectionError("flaky")
            return _FakeResponse(b"ok")

        monkeypatch.setattr("data_pipeline.storage.cache.requests.get", fake_get)
        sleeps, fake_sleep = _recording_sleep()
        fetch_with_cache(
            "https://example.test/x", tmp_path / "cache", "jitter",
            base_delay=1.0, sleep=fake_sleep, rng=random.Random(0),
        )
        probe = random.Random(0)
        expected = [
            min(60.0, 1.0 * 2**0) * probe.uniform(0.5, 1.5),
            min(60.0, 1.0 * 2**1) * probe.uniform(0.5, 1.5),
        ]
        assert sleeps == expected
        # Bounds: exponential base scaled by jitter in [0.5, 1.5].
        assert 0.5 <= sleeps[0] <= 1.5
        assert 1.0 <= sleeps[1] <= 3.0

    def test_mid_body_content_failure_is_retried(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        good = _FakeResponse(b"recovered-body")
        flaky = _ChunkedThenOkResponse(b"must-not-be-cached")
        # The same fake raises on first .content access, then would
        # return its body; use two responses to prove a fresh fetch.
        responses = iter([flaky, good])
        calls = 0

        def fake_get(url: str, **kwargs: object) -> _FakeResponse:
            nonlocal calls
            calls += 1
            return next(responses)

        monkeypatch.setattr("data_pipeline.storage.cache.requests.get", fake_get)
        sleeps, fake_sleep = _recording_sleep()
        content, _, hit = fetch_with_cache(
            "https://example.test/x", tmp_path / "cache", "chunked",
            sleep=fake_sleep, rng=random.Random(0),
        )
        assert (content, hit) == (b"recovered-body", False)
        assert calls == 2
        assert len(sleeps) == 1
        assert (tmp_path / "cache" / "chunked.cache").read_bytes() == b"recovered-body"

    def test_http_error_with_none_response_not_retried(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        calls = 0

        def fake_get(url: str, **kwargs: object) -> None:
            nonlocal calls
            calls += 1
            raise requests.HTTPError("boom", response=None)

        monkeypatch.setattr("data_pipeline.storage.cache.requests.get", fake_get)
        sleeps, fake_sleep = _recording_sleep()
        with pytest.raises(requests.HTTPError):
            fetch_with_cache(
                "https://example.test/x", tmp_path / "cache", "noresp",
                sleep=fake_sleep, rng=random.Random(0),
            )
        # Classification is by exception type + status only: an
        # HTTPError without a response status is not retryable.
        assert calls == 1
        assert sleeps == []
        assert not (tmp_path / "cache" / "noresp.cache").exists()

    def test_non_retryable_exception_propagates_immediately(
        self, tmp_path: Path, monkeypatch
    ) -> None:
        calls = 0

        def fake_get(url: str, **kwargs: object) -> None:
            nonlocal calls
            calls += 1
            raise ValueError("bad url")

        monkeypatch.setattr("data_pipeline.storage.cache.requests.get", fake_get)
        sleeps, fake_sleep = _recording_sleep()
        with pytest.raises(ValueError):
            fetch_with_cache(
                "https://example.test/x", tmp_path / "cache", "bad",
                sleep=fake_sleep, rng=random.Random(0),
            )
        assert calls == 1 and sleeps == []

    def test_cache_hit_skips_network(self, tmp_path: Path, monkeypatch) -> None:
        cache_dir = tmp_path / "cache"
        cache_dir.mkdir(parents=True)
        (cache_dir / "hit.cache").write_bytes(b"cached")
        (cache_dir / "hit.meta").write_text("fetched=0\n")

        def fake_get(url: str, **kwargs: object) -> None:
            raise AssertionError("network must not be called on a cache hit")

        monkeypatch.setattr("data_pipeline.storage.cache.requests.get", fake_get)
        content, digest, hit = fetch_with_cache(
            "https://example.test/x", cache_dir, "hit", ttl_days=7,
        )
        assert (content, hit) == (b"cached", True)
        assert digest == hashlib.sha256(b"cached").hexdigest()


class TestScrubSecrets:
    """Shared secret scrubbing for log text (item 3)."""

    def test_strips_userinfo(self) -> None:
        text = "failed for url: https://user:pass123@example.test/x?a=1"
        out = scrub_secrets(text)
        assert "pass123" not in out
        assert "user" not in out
        assert out == "failed for url: https://example.test/x?a=1"

    def test_redacts_api_key_query_param(self) -> None:
        text = (
            "404 for url: https://api.example.test/data"
            "?series_id=GDP&api_key=SUPERSECRET&file_type=json"
        )
        out = scrub_secrets(text)
        assert "SUPERSECRET" not in out
        assert "api_key=REDACTED" in out
        assert "series_id=GDP" in out  # non-secret params preserved
        assert "file_type=json" in out

    def test_redacts_subscription_key_and_key_params(self) -> None:
        text = "?subscription-key=SUBSECRET&key=KEYSECRET&format=json"
        out = scrub_secrets(text)
        assert "SUBSECRET" not in out and "KEYSECRET" not in out
        assert "subscription-key=REDACTED" in out
        assert "key=REDACTED" in out
        assert "format=json" in out

    def test_redacts_at_end_and_whitespace_boundaries(self) -> None:
        out = scrub_secrets("boom api_key=TAILSECRET (Caused by stuff)")
        assert "TAILSECRET" not in out
        assert "api_key=REDACTED" in out

    def test_case_insensitive_param_names_preserve_name(self) -> None:
        out = scrub_secrets("?API_KEY=UPPERSECRET&x=1")
        assert "UPPERSECRET" not in out
        assert "API_KEY=REDACTED" in out

    def test_does_not_redact_similar_param_names(self) -> None:
        # ``monkey`` merely contains ``key``; it is not the ``key`` param.
        out = scrub_secrets("?monkey=business&keyboard=piano")
        assert out == "?monkey=business&keyboard=piano"

    def test_redacts_fragment_and_semicolon_secrets(self) -> None:
        out = scrub_secrets("https://h/x#api_key=FRAGSECRET")
        assert "FRAGSECRET" not in out
        out2 = scrub_secrets("https://h/x?y=1;api_key=SEMISECRET")
        assert "SEMISECRET" not in out2

    def test_redacts_key_name_variants_and_unencoded_password(self) -> None:
        assert "S1" not in scrub_secrets("?api-key=S1&x=1")
        assert "S2" not in scrub_secrets("?apikey=S2&x=1")
        out = scrub_secrets("https://user:p@ss@host.test/x")
        assert "p@ss" not in out and "ss@host" not in out
        assert out == "https://host.test/x"

    def test_redacts_header_shaped_secrets(self) -> None:
        out = scrub_secrets("Ocp-Apim-Subscription-Key: HDRSECRET; other=1")
        assert "HDRSECRET" not in out
        assert "Subscription-Key: REDACTED" in out or "subscription-key: REDACTED" in out.lower()
        out2 = scrub_secrets("Authorization: Bearer TOK123 rest")
        assert "TOK123" not in out2
        out3 = scrub_secrets("Authorization: Basic dXNlcjpwYXNz rest")
        assert "dXNlcjpwYXNz" not in out3

    def test_realistic_requests_message_both_vector_kinds(self) -> None:
        text = (
            "HTTPSConnectionPool(host='api.example.test', port=443): "
            "Max retries exceeded with url: "
            "https://user:hunter2@api.example.test/v2?api_key=ABC123&x=1 "
            "(Caused by NewConnectionError)"
        )
        out = scrub_secrets(text)
        assert "hunter2" not in out
        assert "ABC123" not in out
        assert "https://api.example.test/v2?api_key=REDACTED&x=1" in out
