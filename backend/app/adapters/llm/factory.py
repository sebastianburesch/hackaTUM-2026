"""LLM client selection by ``LLM_PROVIDER`` (Abschnitt 13.5, 19.5; BE-23).

``none`` (default) → ``NullLlmClient``: no calls, the steps produce previews. ``mock`` → deterministic offline
provider. ``anthropic`` / ``openai_compatible`` / ``check24`` → real providers. ``check24`` is the hackaTUM LLM
proxy (https://hackatum.check24.de/llm): OpenAI-compatible chat completions behind
``CHECK24_BASE_URL``, ``Authorization: Bearer $LLM_API_KEY``, default model ``deepseek-v4.1-flash`` (JSON mode). Every real provider is wrapped in
:class:`GovernedLlmClient` (cache, budget guard, cost tracking).

Without an API key a real provider silently degrades to ``NullLlmClient`` – the app stays fully functional
(Abschnitt 2.4). The backbone currently passes only ``model`` and ``base_url``; all other settings are read from
``options`` when present and otherwise from the same environment variables ``app.settings`` uses (see
``docs/contracts/CCR-0123-llm-client-wiring.md`` for the bootstrap change that passes them explicitly, including
the ``llm_calls`` repository for the persistent cache and the admin cost page).
"""

import os
from collections.abc import Mapping
from typing import cast

import structlog

from app.adapters.llm.anthropic import DEFAULT_MODEL as ANTHROPIC_DEFAULT_MODEL
from app.adapters.llm.anthropic import AnthropicClient
from app.adapters.llm.base import CompletionProvider
from app.adapters.llm.governed import GovernedLlmClient
from app.adapters.llm.http import Transport
from app.adapters.llm.mock import MockLlmClient
from app.adapters.llm.null import NullLlmClient
from app.adapters.llm.openai_compatible import OpenAICompatibleClient
from app.ports.metadata import LlmCallRepository
from app.ports.services import LlmClient

log = structlog.get_logger("llm")

PROVIDERS = ("none", "mock", "anthropic", "openai_compatible", "check24")
CHECK24_BASE_URL = "https://llm.hackatum.check24.de/api/v1/proxy/openai/auto/v1"
CHECK24_DEFAULT_MODEL = "deepseek-v4.1-flash"


class UnknownLlmProvider(ValueError):
    pass


def _opt(options: Mapping[str, object], key: str, env: str) -> str | None:
    value = options.get(key)
    if value is None:
        value = os.environ.get(env)
    text = str(value).strip() if value is not None else ""
    return text or None


def _float(options: Mapping[str, object], key: str, env: str, default: float) -> float:
    value = _opt(options, key, env)
    try:
        return float(value) if value is not None else default
    except ValueError:
        return default


def create_llm_client(provider: str, options: Mapping[str, object]) -> LlmClient:
    """Options (all optional): ``model``, ``model_cheap``, ``api_key``, ``base_url``, ``price_input_per_mtok_eur``,
    ``price_output_per_mtok_eur``, ``daily_budget_eur``, ``llm_calls`` (``LlmCallRepository``), ``transport``."""
    provider = (provider or "none").strip().lower()
    if provider == "none":
        return NullLlmClient()
    if provider not in PROVIDERS:
        raise UnknownLlmProvider(f"unknown LLM provider {provider!r}; expected one of {', '.join(PROVIDERS)}")

    api_key = _opt(options, "api_key", "LLM_API_KEY")
    base_url = _opt(options, "base_url", "LLM_BASE_URL")
    transport = options.get("transport")
    transport_fn: Transport | None = transport if callable(transport) else None
    model = _opt(options, "model", "LLM_MODEL")
    inner: CompletionProvider
    if provider == "mock":
        inner = MockLlmClient()
        model = model or "mock-1"
    elif provider == "anthropic":
        if not api_key:
            log.warning("llm_disabled_no_key", provider=provider)
            return NullLlmClient()
        inner = AnthropicClient(api_key, base_url=base_url, transport=transport_fn)
        model = model or ANTHROPIC_DEFAULT_MODEL
    elif provider == "check24":
        if not api_key:
            log.warning("llm_disabled_no_key", provider=provider)
            return NullLlmClient()
        inner = OpenAICompatibleClient(
            api_key,
            base_url=base_url or CHECK24_BASE_URL,
            transport=transport_fn,
            timeout_s=120.0,
            json_mode="json_object",
            reasoning_headroom_tokens=2048,
            name="check24",
        )
        model = model or CHECK24_DEFAULT_MODEL
    else:
        if not api_key and not base_url:
            log.warning("llm_disabled_no_key", provider=provider)
            return NullLlmClient()
        if not model:
            log.warning("llm_disabled_no_model", provider=provider)
            return NullLlmClient()
        inner = OpenAICompatibleClient(api_key, base_url=base_url, transport=transport_fn)

    calls = options.get("llm_calls")
    return GovernedLlmClient(
        inner,
        model=model,
        model_cheap=_opt(options, "model_cheap", "LLM_MODEL_CHEAP"),
        price_input_per_mtok_eur=_float(
            options, "price_input_per_mtok_eur", "LLM_PRICE_INPUT_PER_MTOK_EUR", 0.0
        ),
        price_output_per_mtok_eur=_float(
            options, "price_output_per_mtok_eur", "LLM_PRICE_OUTPUT_PER_MTOK_EUR", 0.0
        ),
        daily_budget_eur=_float(options, "daily_budget_eur", "LLM_DAILY_BUDGET_EUR", 150.0),
        calls=cast(LlmCallRepository, calls) if _is_call_repository(calls) else None,
    )


def _is_call_repository(value: object) -> bool:
    return all(callable(getattr(value, name, None)) for name in ("record", "find_valid", "cost_since"))
