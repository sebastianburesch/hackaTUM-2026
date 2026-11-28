"""Minimal JSON-over-HTTPS transport for the LLM providers (stdlib only – no new dependency, Abschnitt 4).

Tests inject a fake :data:`Transport`; nothing in the test suite ever opens a socket.
"""

import json
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any

from app.adapters.llm.base import ProviderError

Transport = Callable[[str, Mapping[str, str], bytes, float], tuple[int, bytes]]
"""(url, headers, body, timeout seconds) → (HTTP status, response body)."""

RETRY_STATUSES = frozenset({408, 409, 429, 500, 502, 503, 504, 529})


def urllib_transport(url: str, headers: Mapping[str, str], body: bytes, timeout: float) -> tuple[int, bytes]:
    if not url.startswith(("https://", "http://")):
        raise ProviderError(f"refusing non-HTTP(S) LLM endpoint {url!r}")
    request = urllib.request.Request(url, data=body, headers=dict(headers), method="POST")  # noqa: S310
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 (scheme checked above)
            return int(response.status), bytes(response.read())
    except urllib.error.HTTPError as error:
        return int(error.code), bytes(error.read() or b"")
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise ProviderError(f"LLM endpoint unreachable: {error}") from error


def post_json(
    transport: Transport,
    url: str,
    headers: Mapping[str, str],
    body: Mapping[str, Any],
    *,
    timeout: float,
    max_retries: int = 1,
    backoff_s: float = 2.0,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """POST ``body`` as JSON; retries transient statuses (429/5xx/529) ``max_retries`` times."""
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    all_headers = {"content-type": "application/json", **headers}
    attempt = 0
    while True:
        status, raw = transport(url, all_headers, data, timeout)
        if status in RETRY_STATUSES and attempt < max_retries:
            attempt += 1
            sleep(backoff_s * attempt)
            continue
        if status != 200:
            raise ProviderError(f"HTTP {status}: {raw[:300].decode('utf-8', 'replace')}")
        try:
            parsed = json.loads(raw)
        except ValueError as error:
            raise ProviderError("response is not JSON") from error
        if not isinstance(parsed, dict):
            raise ProviderError("response is not a JSON object")
        return parsed
