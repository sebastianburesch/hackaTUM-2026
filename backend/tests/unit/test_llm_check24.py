"""CHECK24 hackaTUM LLM proxy: OpenAI-compatible chat completions, Bearer key, JSON mode with the schema in the prompt."""

import json
from collections.abc import Mapping

from app.adapters.llm.client import (
    CHECK24_BASE_URL,
    CHECK24_DEFAULT_MODEL,
    GovernedLlmClient,
    NullLlmClient,
    create_llm_client,
)
from app.adapters.llm.openai_compatible import OpenAICompatibleClient
from app.settings import Settings

SCHEMA = {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}


def test_check24_request_and_response() -> None:
    sent: list[tuple[str, Mapping[str, str], dict[str, object]]] = []

    def transport(url: str, headers: Mapping[str, str], body: bytes, timeout: float) -> tuple[int, bytes]:
        sent.append((url, headers, json.loads(body)))
        answer = {
            "model": CHECK24_DEFAULT_MODEL,
            "choices": [{"message": {"content": '{"text": "ok"}'}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 12, "completion_tokens": 3},
        }
        return 200, json.dumps(answer).encode()

    client = OpenAICompatibleClient(
        "secret", base_url=CHECK24_BASE_URL, transport=transport, json_mode="json_object", name="check24"
    )
    result = client.complete(
        model=CHECK24_DEFAULT_MODEL,
        system="sys",
        user="hi",
        schema=SCHEMA,
        schema_name="s",
        max_output_tokens=50,
    )
    url, headers, body = sent[0]
    assert url == "https://llm.hackatum.check24.de/api/v1/proxy/openai/auto/v1/chat/completions"
    assert headers["authorization"] == "Bearer secret"
    assert body["model"] == "deepseek-v4.1-flash"
    assert body["response_format"] == {"type": "json_object"}
    messages = body["messages"]
    assert isinstance(messages, list) and '"required": ["text"]' in messages[0]["content"]
    assert result.content == {"text": "ok"} and result.input_tokens == 12 and result.output_tokens == 3


def test_check24_factory_needs_a_key() -> None:
    assert isinstance(create_llm_client(Settings(llm_provider="check24", llm_api_key="")), NullLlmClient)
    assert isinstance(create_llm_client(Settings(llm_provider="check24", llm_api_key="k")), GovernedLlmClient)
