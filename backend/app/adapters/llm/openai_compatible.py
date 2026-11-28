"""``OpenAICompatibleClient`` (Steckbrief BE-23): any ``/chat/completions`` endpoint (hosted or self-hosted, e.g.
vLLM/Ollama gateways) with temperature 0 and ``response_format: json_schema``. Plain HTTPS, no SDK."""

from collections.abc import Mapping
from typing import Any

from app.adapters.llm.base import Completion, ProviderError, parse_json_object
from app.adapters.llm.http import Transport, post_json, urllib_transport

DEFAULT_BASE_URL = "https://api.openai.com/v1"


class OpenAICompatibleClient:
    def __init__(
        self,
        api_key: str | None,
        *,
        base_url: str | None = None,
        timeout_s: float = 60.0,
        transport: Transport | None = None,
    ) -> None:
        self._key = api_key
        self._url = (base_url or DEFAULT_BASE_URL).rstrip("/") + "/chat/completions"
        self._timeout = timeout_s
        self._transport = transport or urllib_transport

    @property
    def name(self) -> str:
        return "openai_compatible"

    def headers(self) -> Mapping[str, str]:
        return {"authorization": f"Bearer {self._key}"} if self._key else {}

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
        body = {
            "model": model,
            "temperature": 0,
            "max_tokens": max_output_tokens,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": {
                "type": "json_schema",
                "json_schema": {"name": schema_name, "schema": schema, "strict": True},
            },
        }
        data = post_json(self._transport, self._url, self.headers(), body, timeout=self._timeout)
        choices = data.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            raise ProviderError("unexpected chat completion envelope")
        message = choices[0].get("message") or {}
        text = str(message.get("content") or "") if isinstance(message, dict) else ""
        usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
        assert isinstance(usage, dict)
        refused = choices[0].get("finish_reason") == "content_filter" or bool(
            isinstance(message, dict) and message.get("refusal")
        )
        return Completion(
            content=None if refused else parse_json_object(text),
            raw_text=text,
            model=str(data.get("model") or model),
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
            refused=refused,
        )
