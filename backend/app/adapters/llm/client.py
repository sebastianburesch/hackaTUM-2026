"""The ``LlmClient`` port implementations and their selection by ``LLM_PROVIDER`` (Abschnitt 2.4, 13.5, 19.5, 26;
BE-23).

``create_llm_client``: ``none`` (default) → ``NullLlmClient``: no calls, the steps produce previews. ``mock`` →
deterministic offline provider. ``anthropic`` / ``openai_compatible`` / ``check24`` → real providers. ``check24`` is
the hackaTUM LLM proxy (https://hackatum.check24.de/llm): OpenAI-compatible chat completions behind
``CHECK24_BASE_URL``, ``Authorization: Bearer $LLM_API_KEY``, default model ``deepseek-v4.1-flash`` (JSON mode).
Without an API key a real provider silently degrades to ``NullLlmClient`` – the app stays fully functional.

Every real provider is wrapped in ``GovernedLlmClient``. Per call, in this order:

1. **Cache** – ``prompt_hash = sha256(provider|model|template_id|template_version|canonical payload)``; a valid
   earlier answer (``llm_calls.find_valid`` or, without a repository, an in-process cache) means no call.
2. **Budget guard** – estimated cost (tokens ≈ characters / 4, output = ``max_output_tokens``) plus today's spend
   (``llm_calls.cost_since(UTC midnight)``) must stay below ``daily_budget_eur``; otherwise ``None``.
3. **Call** – provider errors, refusals and timeouts become ``None`` (the step falls back to the text block).
4. **Record** – one ``llm_calls`` row per call or cache hit (tokens, € cost, cached, schema-valid, retried).

The client never raises into a step and never decides anything about ranking; it only returns JSON.

Token prices (``LLM_PRICE_INPUT_PER_MTOK_EUR``/``…_OUTPUT_…``): configured prices win. Without configuration the list
prices below apply – Anthropic USD list prices per million tokens (claude-api reference, cached 2026-11-03), used
1:1 as EUR, i.e. an approximation that errs on the high side for USD > EUR. Unknown models without configured
prices cost 0.
"""

import threading
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import structlog
from pydantic import ValidationError

from app.adapters.llm.anthropic import DEFAULT_MODEL as ANTHROPIC_DEFAULT_MODEL
from app.adapters.llm.anthropic import AnthropicClient
from app.adapters.llm.base import (
    CompletionProvider,
    ProviderError,
    Transport,
    estimate_tokens,
    prompt_hash,
    split_request,
    strict_json_schema,
)
from app.adapters.llm.mock import MockLlmClient
from app.adapters.llm.openai_compatible import OpenAICompatibleClient
from app.domain.models.llm import LlmRequest, LlmResponse
from app.ports.metadata import LlmCallRecord, LlmCallRepository
from app.ports.services import LlmClient
from app.settings import Settings

log = structlog.get_logger("llm")

PROVIDERS = ("none", "mock", "anthropic", "openai_compatible", "check24")
CHECK24_BASE_URL = "https://llm.hackatum.check24.de/api/v1/proxy/openai/auto/v1"
CHECK24_DEFAULT_MODEL = "deepseek-v4.1-flash"

# --- pricing ----------------------------------------------------------------------------------------------
LIST_PRICES_PER_MTOK: dict[str, tuple[float, float]] = {
    "claude-opus-5-5": (4.0, 20.0),
    "claude-opus-5": (5.0, 25.0),
    "claude-sonnet-5-5": (2.0, 10.0),
    "claude-sonnet-5": (2.0, 10.0),
    "claude-haiku-5-5": (0.10, 0.50),
    # CHECK24 hackaTUM proxy (USD list prices of https://hackatum.check24.de/llm, used 1:1 as EUR); v4.1 is not
    # listed there yet – the v4 flash price is used as the approximation.
    "deepseek-v4-flash": (0.19, 0.51),
    "deepseek-v4.1-flash": (0.19, 0.51),
}


@dataclass(frozen=True)
class Pricing:
    input_per_mtok_eur: float
    output_per_mtok_eur: float

    def cost(self, input_tokens: int, output_tokens: int) -> float:
        return (input_tokens * self.input_per_mtok_eur + output_tokens * self.output_per_mtok_eur) / 1_000_000


def pricing_for(model: str, configured_input: float = 0.0, configured_output: float = 0.0) -> Pricing:
    if configured_input > 0 or configured_output > 0:
        return Pricing(configured_input, configured_output)
    listed = LIST_PRICES_PER_MTOK.get(model)
    return Pricing(*listed) if listed else Pricing(0.0, 0.0)


# --- NullLlmClient (the default: no calls, previews instead) ----------------------------------------------


class NullLlmClient:
    @property
    def enabled(self) -> bool:
        return False

    @property
    def provider(self) -> str:
        return "none"

    def complete_json(self, req: LlmRequest) -> LlmResponse | None:
        return None


# --- GovernedLlmClient (cache, budget guard, cost tracking around every real provider) ---------------------

CHEAP_PURPOSES = frozenset({"module_naming"})
"""Purposes served by ``LLM_MODEL_CHEAP`` when configured (Steckbrief: günstiges Modell für Modulnamen)."""


class GovernedLlmClient:
    def __init__(
        self,
        provider: CompletionProvider,
        *,
        model: str,
        model_cheap: str | None = None,
        price_input_per_mtok_eur: float = 0.0,
        price_output_per_mtok_eur: float = 0.0,
        daily_budget_eur: float = 150.0,
        calls: LlmCallRepository | None = None,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._provider = provider
        self._model = model
        self._model_cheap = model_cheap or model
        self._prices = (price_input_per_mtok_eur, price_output_per_mtok_eur)
        self._daily_budget = daily_budget_eur
        self._calls = calls
        self._clock = clock
        self._lock = threading.Lock()
        self._memory_cache: dict[str, LlmResponse] = {}
        self._memory_spend: list[tuple[datetime, float]] = []
        self.provider_calls = 0
        """Number of real provider calls made by this instance (cache hits excluded)."""

    # --- LlmClient port ---------------------------------------------------------------------------------
    @property
    def enabled(self) -> bool:
        return True

    @property
    def provider(self) -> str:
        return self._provider.name

    def model_for(self, purpose: str) -> str:
        return self._model_cheap if purpose in CHEAP_PURPOSES else self._model

    def pricing(self, model: str) -> Pricing:
        return pricing_for(model, *self._prices)

    def complete_json(self, req: LlmRequest) -> LlmResponse | None:
        model = self.model_for(req.purpose)
        digest = prompt_hash(self.provider, model, req)
        retried = req.payload.model_dump(mode="json").get("correction_hint") is not None

        cached = self._lookup(digest)
        if cached is not None:
            self._record(
                req,
                digest,
                cached.model,
                0,
                0,
                0.0,
                cached=True,
                valid=True,
                retried=retried,
                reason=None,
                content=cached.content,
            )
            return cached.model_copy(update={"cached": True, "input_tokens": 0, "output_tokens": 0})

        system, user = split_request(req)
        estimate = self.pricing(model).cost(estimate_tokens(system, user), req.max_output_tokens)
        spent = self._spent_today()
        if spent + estimate > self._daily_budget:
            log.warning(
                "llm_budget_exhausted", spent_eur=round(spent, 4), daily_budget_eur=self._daily_budget
            )
            return None

        try:
            with self._lock:
                self.provider_calls += 1
            completion = self._provider.complete(
                model=model,
                system=system,
                user=user,
                schema=strict_json_schema(req.response_schema),
                schema_name=req.template_id,
                max_output_tokens=req.max_output_tokens,
            )
        except (ProviderError, OSError, ValueError) as error:
            log.warning("llm_call_failed", provider=self.provider, error=str(error)[:300])
            return None

        cost = self.pricing(completion.model).cost(completion.input_tokens, completion.output_tokens)
        content = completion.content
        reason: str | None = None
        if completion.refused:
            reason = "refusal"
        elif content is None:
            reason = "no JSON object in answer"
        else:
            try:
                req.response_schema.model_validate(content)
            except ValidationError as error:
                reason = f"schema: {error.errors()[0].get('msg', 'invalid')}"
        self._record(
            req,
            digest,
            completion.model,
            completion.input_tokens,
            completion.output_tokens,
            cost,
            cached=False,
            valid=reason is None,
            retried=retried,
            reason=reason,
            content=content,
        )
        if completion.refused:
            return None
        response = LlmResponse(
            content=content or {},
            provider=self.provider,
            model=completion.model,
            input_tokens=completion.input_tokens,
            output_tokens=completion.output_tokens,
            cached=False,
            prompt_hash=digest,
        )
        if reason is None and self._calls is None:
            with self._lock:
                self._memory_cache[digest] = response
        return response

    # --- internals --------------------------------------------------------------------------------------
    def _lookup(self, digest: str) -> LlmResponse | None:
        if self._calls is None:
            with self._lock:
                return self._memory_cache.get(digest)
        record = self._calls.find_valid(digest)
        if record is None or record.response is None:
            return None
        return LlmResponse(
            content=dict(record.response),
            provider=record.provider,
            model=record.model,
            input_tokens=record.input_tokens,
            output_tokens=record.output_tokens,
            cached=True,
            prompt_hash=digest,
        )

    def _spent_today(self) -> float:
        now = self._clock()
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
        if self._calls is not None:
            return self._calls.cost_since(midnight)
        with self._lock:
            return sum(cost for at, cost in self._memory_spend if at >= midnight)

    def _record(
        self,
        req: LlmRequest,
        digest: str,
        model: str,
        input_tokens: int,
        output_tokens: int,
        cost: float,
        *,
        cached: bool,
        valid: bool,
        retried: bool,
        reason: str | None,
        content: dict[str, Any] | None,
    ) -> None:
        now = self._clock()
        if self._calls is None:
            with self._lock:
                self._memory_spend.append((now, cost))
            return
        self._calls.record(
            LlmCallRecord(
                id=str(uuid.uuid4()),
                analysis_id=None,
                purpose=req.purpose,
                prompt_hash=digest,
                provider=self.provider,
                model=model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                cost_eur=round(cost, 6),
                cached=cached,
                valid=valid,
                retried=retried,
                rejection_reason=reason,
                response=content,
                created_at=now,
            )
        )


# --- selection --------------------------------------------------------------------------------------------


class UnknownLlmProvider(ValueError):
    pass


def _clean(value: str | None) -> str | None:
    text = value.strip() if value is not None else ""
    return text or None


def create_llm_client(
    settings: Settings, calls: LlmCallRepository | None = None, *, transport: Transport | None = None
) -> LlmClient:
    """``calls`` backs the persistent cache and the admin cost page; ``transport`` is a test seam."""
    provider = (settings.llm_provider or "none").strip().lower()
    if provider == "none":
        return NullLlmClient()
    if provider not in PROVIDERS:
        raise UnknownLlmProvider(f"unknown LLM provider {provider!r}; expected one of {', '.join(PROVIDERS)}")

    api_key = _clean(settings.llm_api_key)
    base_url = _clean(settings.llm_base_url)
    model = _clean(settings.llm_model)
    inner: CompletionProvider
    if provider == "mock":
        inner = MockLlmClient()
        model = model or "mock-1"
    elif provider == "anthropic":
        if not api_key:
            log.warning("llm_disabled_no_key", provider=provider)
            return NullLlmClient()
        inner = AnthropicClient(api_key, base_url=base_url, transport=transport)
        model = model or ANTHROPIC_DEFAULT_MODEL
    elif provider == "check24":
        if not api_key:
            log.warning("llm_disabled_no_key", provider=provider)
            return NullLlmClient()
        inner = OpenAICompatibleClient(
            api_key,
            base_url=base_url or CHECK24_BASE_URL,
            transport=transport,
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
        inner = OpenAICompatibleClient(api_key, base_url=base_url, transport=transport)

    return GovernedLlmClient(
        inner,
        model=model,
        model_cheap=_clean(settings.llm_model_cheap),
        price_input_per_mtok_eur=settings.llm_price_input_per_mtok_eur,
        price_output_per_mtok_eur=settings.llm_price_output_per_mtok_eur,
        daily_budget_eur=settings.llm_daily_budget_eur,
        calls=calls,
    )
