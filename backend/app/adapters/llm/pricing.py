"""Token prices for cost tracking (Abschnitt 19.5: ``LLM_PRICE_INPUT_PER_MTOK_EUR``/``…_OUTPUT_…``).

Configured prices win. Without configuration the list prices below apply – Anthropic USD list prices per million
tokens (claude-api reference, cached 2026-11-03), used 1:1 as EUR, i.e. an approximation that errs on the high
side for USD > EUR. Unknown models without configured prices cost 0 and are flagged in the logs.
"""

from dataclasses import dataclass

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
