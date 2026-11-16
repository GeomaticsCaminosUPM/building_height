"""Shared retry-with-backoff helper for the sources that talk to an
external HTTP service (GHS-BUILT-H, GlobalBuildingAtlas).

Only retries failures that are actually likely to be transient: a
timeout, a connection error, or a 5xx server error, or a 429 (the
server's own "slow down and retry" signal). A 404 is a real answer
("this tile does not exist", e.g. an all-ocean GBA tile or a withheld
Copernicus tile), not a transient failure, and retrying it would only
waste time and hide the real, permanent reason a source came back
empty.

Copernicus GLO-30 is read through rasterio's /vsicurl/, not through
this module directly (see sources/copernicus_dsm.py): GDAL has its own
native HTTP retry configuration (GDAL_HTTP_MAX_RETRY /
GDAL_HTTP_RETRY_DELAY), used there instead of wrapping every windowed
raster read in Python-level retry logic.
"""

from __future__ import annotations

import time
from typing import Callable

import requests

from building_height.remote._logging import get_logger

logger = get_logger(__name__)

DEFAULT_MAX_ATTEMPTS = 3
DEFAULT_BACKOFF_SECONDS = 2.0

_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


def _is_retryable(exc: Exception) -> bool:
    """Return whether a request failure is likely transient.

    Args:
        exc (Exception): The raised exception.

    Returns:
        bool: ``True`` for timeouts, connection errors, 429 and 5xx responses.
    """
    if isinstance(exc, (requests.exceptions.Timeout, requests.exceptions.ConnectionError)):
        return True
    if isinstance(exc, requests.exceptions.HTTPError):
        response = exc.response
        return response is not None and response.status_code in _RETRYABLE_STATUS_CODES
    return False


def request_with_retry(
    request_fn: Callable[[], requests.Response],
    description: str,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
    backoff_seconds: float = DEFAULT_BACKOFF_SECONDS,
    ignore_status_codes: frozenset[int] = frozenset(),
) -> requests.Response:
    """Call ``request_fn``, retrying on transient failures only.

    Args:
        request_fn (Callable[[], requests.Response]): Zero-argument callable
            performing one HTTP request, e.g.
            ``lambda: requests.get(url, timeout=30)``; re-called on each retry.
        description (str): Short label for log messages, e.g.
            ``"GHS-BUILT-H tile R8_C12"``.
        max_attempts (int): Total attempts, including the first.
        backoff_seconds (float): Delay before the second attempt, doubled on
            each subsequent one.
        ignore_status_codes (frozenset[int]): Status codes that are a real
            answer rather than a failure (e.g. ``{404}`` for a missing tile);
            returned as-is without raising or retrying.

    Returns:
        requests.Response: The successful response, or one whose status is
            in ``ignore_status_codes``.

    Raises:
        requests.exceptions.RequestException: The last exception, once
            ``max_attempts`` is exhausted, or immediately for a
            non-retryable failure.
    """
    last_exc: Exception | None = None
    for attempt in range(1, max_attempts + 1):
        try:
            response = request_fn()
            if response.status_code in ignore_status_codes:
                return response
            response.raise_for_status()
            if attempt > 1:
                logger.info("%s: succeeded on attempt %d/%d", description, attempt, max_attempts)
            return response
        except requests.exceptions.RequestException as exc:
            last_exc = exc
            if not _is_retryable(exc) or attempt == max_attempts:
                logger.warning(
                    "%s: failed on attempt %d/%d with %s, not retrying further (%s).",
                    description,
                    attempt,
                    max_attempts,
                    type(exc).__name__,
                    "non-retryable failure" if not _is_retryable(exc) else "attempts exhausted",
                )
                raise
            delay = backoff_seconds * (2 ** (attempt - 1))
            logger.warning(
                "%s: attempt %d/%d failed with %s, retrying in %.0fs.",
                description,
                attempt,
                max_attempts,
                type(exc).__name__,
                delay,
            )
            time.sleep(delay)

    # Unreachable in practice (the loop always returns or raises), kept
    # only so a type checker sees every path either returns or raises.
    assert last_exc is not None
    raise last_exc
