"""``OpenAICompatibleClient`` (Steckbrief BE-23): any ``/chat/completions`` endpoint (hosted or self-hosted, e.g.
vLLM/Ollama gateways or the CHECK24 hackaTUM proxy) with temperature 0. Plain HTTPS, no SDK.

Structured output: ``json_mode="json_schema"`` sends ``response_format: json_schema`` (OpenAI models);
``json_mode="json_object"`` sends ``response_format: json_object`` and puts the schema into the system prompt –
for models that only support JSON mode (e.g. DeepSeek). ``reasoning_headroom_tokens`` is added to ``max_tokens``
because reasoning models count their thinking as completion tokens.
"""

import json
from collections.abc import Mapping
from typing import Any, Literal

from app.adapters.llm.base import Completion, ProviderError, parse_json_object
from app.adapters.llm.http import Transport, post_json, urllib_transport

DEFAULT_BASE_URL = "https://api.openai.com/v1"
JsonMode = Literal["json_schema", "json_object"]


class OpenAICompatibleClient:
    def __init__(
        self,
        api_key: str | None,
        *,
        base_url: str | None = None,
        timeout_s: float = 60.0,
        transport: Transport | None = None,
        json_mode: JsonMode = "json_schema",
        reasoning_headroom_tokens: int = 0,
        name: str = "openai_compatible",
    ) -> None:
        self._key = api_key
        self._json_mode: JsonMode = json_mode
        self._headroom = reasoning_headroom_tokens
        self._name = name
        self._url = (base_url or DEFAULT_BASE_URL).rstrip("/") + "/chat/completions"
        self._timeout = timeout_s
        self._transport = transport or urllib_transport

    @property
    def name(self) -> str:
        return self._name

    def headers(self) -> Mapping[str, str]:
        return {"authorization": f"Bearer {self._key}"} if self._key else {}

    def build_body(
        self,
        *,
        model: str,
        system: str,
        user: str,
        schema: dict[str, Any],
        schema_name: str,
        max_output_tokens: int,
    ) -> dict[str, Any]:
        response_format: dict[str, Any]
        if self._json_mode == "json_object":
            system = (
                f"{system}\n\nAnswer with exactly one JSON object (no Markdown, no prose) that validates against "
                f"this JSON schema:\n{json.dumps(schema, ensure_ascii=False, sort_keys=True)}"
            )
            response_format = {"type": "json_object"}
        else:
            response_format = {
                "type": "json_schema",
                "json_schema": {"name": schema_name, "schema": schema, "strict": True},
            }
        return {
            "model": model,
            "temperature": 0,
            "max_tokens": max_output_tokens + self._headroom,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "response_format": response_format,
        }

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
            model=model,
            system=system,
            user=user,
            schema=schema,
            schema_name=schema_name,
            max_output_tokens=max_output_tokens,
        )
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
