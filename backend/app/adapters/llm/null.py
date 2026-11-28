"""``NullLlmClient`` (Abschnitt 2.4, 13.5): the default. No calls; BE-23 shows previews instead."""

from app.domain.models.llm import LlmRequest, LlmResponse


class NullLlmClient:
    @property
    def enabled(self) -> bool:
        return False

    @property
    def provider(self) -> str:
        return "none"

    def complete_json(self, req: LlmRequest) -> LlmResponse | None:
        return None
