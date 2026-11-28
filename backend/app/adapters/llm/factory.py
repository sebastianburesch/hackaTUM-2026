"""LLM client selection by ``LLM_PROVIDER`` (Abschnitt 13.5). Owned by BE-23 after B5: BE-23 adds the
``openai_compatible``, ``anthropic`` and ``mock`` providers here. The backbone only provides ``none``."""

from collections.abc import Mapping

from app.adapters.llm.null import NullLlmClient
from app.ports.services import LlmClient


class UnknownLlmProvider(ValueError):
    pass


def create_llm_client(provider: str, options: Mapping[str, object]) -> LlmClient:
    if provider in ("", "none"):
        return NullLlmClient()
    raise UnknownLlmProvider(
        f"LLM provider {provider!r} is not implemented yet (BE-23); use LLM_PROVIDER=none"
    )
