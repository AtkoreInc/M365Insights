"""Microsoft Graph HTTP client.

ADR-0003: paging, throttling and retry are implemented here once, for every
module. No module may call Microsoft Graph directly.
"""
from __future__ import annotations

import logging
import random
import time
from typing import Any, Callable, Iterator

import requests

log = logging.getLogger(__name__)

GRAPH_ROOT = "https://graph.microsoft.com"


class GraphError(RuntimeError):
    pass


class GraphClient:
    def __init__(self, token_provider: Callable[[], str], *, version: str = "v1.0",
                 max_retries: int = 5, timeout: int = 120) -> None:
        self._token_provider = token_provider
        self.version = version
        self.max_retries = max_retries
        self.timeout = timeout
        self._session = requests.Session()

    def _url(self, endpoint: str) -> str:
        if endpoint.startswith("http"):
            return endpoint
        return f"{GRAPH_ROOT}/{self.version}/{endpoint.lstrip('/')}"

    def _request(self, url: str,
                 extra_headers: dict[str, str] | None = None) -> requests.Response:
        """Single request with bounded retry and Retry-After compliance."""
        attempt = 0
        while True:
            headers = {
                "Authorization": f"Bearer {self._token_provider()}",
                "Accept": "application/json",
            }
            if extra_headers:
                headers.update(extra_headers)
            resp = self._session.get(url, headers=headers, timeout=self.timeout)

            if resp.status_code == 429 or resp.status_code >= 500:
                attempt += 1
                if attempt > self.max_retries:
                    raise GraphError(
                        f"Graph request failed after {self.max_retries} retries: "
                        f"{resp.status_code} {url}"
                    )
                delay = self._backoff(resp, attempt)
                log.warning("Graph %s on %s; retry %s in %.1fs",
                            resp.status_code, url, attempt, delay)
                time.sleep(delay)
                continue

            if resp.status_code >= 400:
                raise GraphError(f"Graph request failed: {resp.status_code} {resp.text[:500]}")

            return resp

    def _backoff(self, resp: requests.Response, attempt: int) -> float:
        retry_after = resp.headers.get("Retry-After")
        if retry_after:
            try:
                return float(retry_after)
            except ValueError:
                pass
        # Exponential backoff with jitter.
        return min(60.0, (2 ** attempt)) + random.uniform(0, 1)

    # Graph requires this header for "advanced queries" - $count on directory
    # collections, and the endsWith / startsWith / $search operators. Without it
    # the request fails with Request_UnsupportedQuery, which reads like a
    # permission problem but is not one.
    ADVANCED_QUERY_HEADERS = {"ConsistencyLevel": "eventual"}

    def get_json(self, endpoint: str, *, advanced: bool = False) -> dict[str, Any]:
        headers = self.ADVANCED_QUERY_HEADERS if advanced else None
        return self._request(self._url(endpoint), headers).json()

    def get_paged(self, endpoint: str, *,
                  advanced: bool = False) -> Iterator[dict[str, Any]]:
        """Traverse @odata.nextLink to exhaustion.

        ADR-0003: a partial page read is a failed run, never a complete
        dataset. Any exception propagates rather than yielding a short result.

        Set `advanced` for directory queries using $count, endsWith, startsWith
        or $search, which Graph serves only with ConsistencyLevel: eventual.
        """
        url = self._url(endpoint)
        headers = self.ADVANCED_QUERY_HEADERS if advanced else None
        while url:
            payload = self._request(url, headers).json()
            for item in payload.get("value", []):
                yield item
            url = payload.get("@odata.nextLink")

    def get_report_csv(self, endpoint: str) -> str:
        """Microsoft 365 usage report endpoints return CSV via redirect."""
        return self._request(self._url(endpoint)).text
