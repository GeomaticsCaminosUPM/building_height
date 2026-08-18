"""Tests for the shared retry-with-backoff helper, using a fake request
function instead of real network calls, offline and fast."""

from __future__ import annotations

import pytest
import requests

from building_height.remote._retry import request_with_retry


class _FakeResponse:
    def __init__(self, status_code: int):
        self.status_code = status_code

    def raise_for_status(self) -> None:
        if self.status_code >= 400:
            error = requests.exceptions.HTTPError(f"{self.status_code} error")
            error.response = self
            raise error


def test_succeeds_on_first_try_without_sleeping(monkeypatch):
    monkeypatch.setattr("building_height.remote._retry.time.sleep", lambda _: (_ for _ in ()).throw(AssertionError("should not sleep")))
    calls = []

    def _request():
        calls.append(1)
        return _FakeResponse(200)

    result = request_with_retry(_request, "test", max_attempts=3, backoff_seconds=0.01)
    assert result.status_code == 200
    assert len(calls) == 1


def test_retries_on_500_then_succeeds(monkeypatch):
    monkeypatch.setattr("building_height.remote._retry.time.sleep", lambda _: None)
    responses = [_FakeResponse(500), _FakeResponse(200)]

    def _request():
        return responses.pop(0)

    result = request_with_retry(_request, "test", max_attempts=3, backoff_seconds=0.01)
    assert result.status_code == 200


def test_gives_up_after_max_attempts(monkeypatch):
    monkeypatch.setattr("building_height.remote._retry.time.sleep", lambda _: None)

    def _always_500():
        return _FakeResponse(500)

    with pytest.raises(requests.exceptions.HTTPError):
        request_with_retry(_always_500, "test", max_attempts=3, backoff_seconds=0.01)


def test_does_not_retry_a_non_retryable_status(monkeypatch):
    monkeypatch.setattr("building_height.remote._retry.time.sleep", lambda _: (_ for _ in ()).throw(AssertionError("should not retry a 403")))
    calls = []

    def _request():
        calls.append(1)
        return _FakeResponse(403)

    with pytest.raises(requests.exceptions.HTTPError):
        request_with_retry(_request, "test", max_attempts=3, backoff_seconds=0.01)
    assert len(calls) == 1


def test_ignore_status_codes_returns_without_raising():
    def _request():
        return _FakeResponse(404)

    result = request_with_retry(_request, "test", ignore_status_codes=frozenset({404}))
    assert result.status_code == 404


def test_retries_on_connection_error(monkeypatch):
    monkeypatch.setattr("building_height.remote._retry.time.sleep", lambda _: None)
    calls = []

    def _request():
        calls.append(1)
        if len(calls) < 2:
            raise requests.exceptions.ConnectionError("simulated")
        return _FakeResponse(200)

    result = request_with_retry(_request, "test", max_attempts=3, backoff_seconds=0.01)
    assert result.status_code == 200
    assert len(calls) == 2


def test_backoff_delay_doubles_each_attempt(monkeypatch):
    delays = []
    monkeypatch.setattr("building_height.remote._retry.time.sleep", lambda d: delays.append(d))

    def _always_500():
        return _FakeResponse(500)

    with pytest.raises(requests.exceptions.HTTPError):
        request_with_retry(_always_500, "test", max_attempts=3, backoff_seconds=1.0)

    assert delays == [1.0, 2.0]
