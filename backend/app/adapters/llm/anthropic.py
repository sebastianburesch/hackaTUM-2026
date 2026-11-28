"""``AnthropicClient`` (Steckbrief BE-23): Messages API with structured JSON output and a cached system prompt.

Plain HTTPS via :mod:`app.adapters.llm.http` because the ``anthropic`` SDK is not a backend dependency (adding one
needs a CCR, Abschnitt 4). Request shape per the Messages API (``anthropic-version: 2026-10-21``):

- ``system`` as one text block with ``cache_control: ephemeral`` (cached system prompt; prompts below the model's
  minimum cacheable length are simply not cached),
- ``output_config.format = {type: json_schema, schema}`` for structured output,
- ``output_config.effort`` (default ``low``): Claude Opus 5.5 always thinks and rejects ``temperature`` and
  thinking budgets, so the Steckbrief's "Temperatur 0" is not sendable; determinism comes from the prompt cache
  (``prompt_hash``) instead. Thinking tokens count as output, hence ``thinking_headroom_tokens`` on top of the
  350 answer tokens,
- optional server-side refusal fallback (``fallbacks: "default"`` + beta header); the answering model is read
  from the response and used for cost tracking.
"""

from collections.abc import Mapping
from typing import Any

from app.adapters.llm.base import Completion, ProviderError, parse_json_object
from app.adapters.llm.http import Transport, post_json, urllib_transport

DEFAULT_MODEL = "claude-opus-5-5"
DEFAULT_BASE_URL = "https://api.anthropic.com"
API_VERSION = "2026-10-21"
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class AnthropicClient:
    def __init__(
        self,
        api_key: str,
        *,
        base_url: str | None = None,
        effort: str = "low",
        thinking_headroom_tokens: int = 1024,
        refusal_fallback: bool = True,
        timeout_s: float = 60.0,
        transport: Transport | None = None,
    ) -> None:
        if not api_key:
            raise ValueError("AnthropicClient needs an API key")
        self._key = api_key
        self._url = (base_url or DEFAULT_BASE_URL).rstrip("/") + "/v1/messages"
        self._effort = effort
        self._headroom = thinking_headroom_tokens
        self._fallback = refusal_fallback
        self._timeout = timeout_s
        self._transport = transport or urllib_transport

    @property
    def name(self) -> str:
        return "anthropic"

    def build_body(
        self, *, model: str, system: str, user: str, schema: dict[str, Any], max_output_tokens: int
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": model,
            "max_tokens": max_output_tokens + self._headroom,
            "system": [{"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": "user", "content": user}],
            "output_config": {"effort": self._effort, "format": {"type": "json_schema", "schema": schema}},
        }
        if self._fallback:
            body["fallbacks"] = "default"
        return body

    def headers(self) -> Mapping[str, str]:
        headers = {"x-api-key": self._key, "anthropic-version": API_VERSION}
        if self._fallback:
            headers["anthropic-beta"] = FALLBACK_BETA
        return headers

    def complete(
        self,
        *,
        model: str,
        system: str,
        user: str,
        schema: dict[str, Any],
        schema_name: str,
        max_output_tokens: int,
    ) -> Completion:
        body = self.build_body(
            model=model, system=system, user=user, schema=schema, max_output_tokens=max_output_tokens
        )
        data = post_json(self._transport, self._url, self.headers(), body, timeout=self._timeout)
        blocks = data.get("content")
        usage = data.get("usage")
        if not isinstance(blocks, list) or not isinstance(usage, dict):
            raise ProviderError("unexpected Messages API envelope")
        text = "".join(
            str(b.get("text", "")) for b in blocks if isinstance(b, dict) and b.get("type") == "text"
        )
        input_tokens = sum(
            int(usage.get(k) or 0)
            for k in ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
        )
        refused = data.get("stop_reason") == "refusal"
        return Completion(
            content=None if refused else parse_json_object(text),
            raw_text=text,
            model=str(data.get("model") or model),
            input_tokens=input_tokens,
            output_tokens=int(usage.get("output_tokens") or 0),
            refused=refused,
        )
