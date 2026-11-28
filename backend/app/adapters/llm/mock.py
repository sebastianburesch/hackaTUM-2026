"""``MockLlmClient`` (Steckbrief BE-23): deterministic offline provider for tests and demos
(``LLM_PROVIDER=mock``). Never touches the network.

Without a ``responder`` it answers from the request data alone: a judgement that cites the packet's first fact
(and contains no numbers), or module labels made of the module's own folder name. A ``responder`` can script any
answer (dict or raw text) to exercise the validation and correction path.
"""

import json
import re
from collections.abc import Callable
from typing import Any

from app.adapters.llm.base import Completion, estimate_tokens, parse_json_object

Responder = Callable[[str, dict[str, Any]], dict[str, Any] | str]
"""(schema name, request data) → answer."""

_DIGITS = re.compile(r"\d+")


class MockLlmClient:
    def __init__(self, responder: Responder | None = None) -> None:
        self._responder = responder or default_response
        self.calls: list[dict[str, Any]] = []

    @property
    def name(self) -> str:
        return "mock"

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
        data = json.loads(user)
        self.calls.append({"schema": schema_name, "data": data, "system": system})
        answer = self._responder(schema_name, data)
        text = answer if isinstance(answer, str) else json.dumps(answer, ensure_ascii=False, sort_keys=True)
        return Completion(
            content=parse_json_object(text),
            raw_text=text,
            model=model,
            input_tokens=estimate_tokens(system, user),
            output_tokens=min(max_output_tokens, estimate_tokens(text)),
        )


def default_response(schema_name: str, data: dict[str, Any]) -> dict[str, Any]:
    if "modules" in data:
        labels = []
        for module in data["modules"]:
            name = str(module.get("folder") or module["module_id"].split(":")[-1])
            labels.append(
                {
                    "module_id": module["module_id"],
                    "name": name.replace("_", " ").replace("-", " ").title(),
                    "description": f"Bündelt den Code im Ordner {name}.",
                }
            )
        return {"labels": labels}
    packet = data.get("packet", {})
    facts = packet.get("facts") or []
    snippets = packet.get("snippets") or []
    claim: dict[str, Any] = {"text": "Die gemessenen Fakten stützen den Befund.", "fact_ids": [], "spans": []}
    if facts:
        claim["fact_ids"] = [facts[0]["ref"]]
    elif snippets:
        s = snippets[0]
        claim["spans"] = [{"path": s["path"], "start_line": s["start_line"], "end_line": s["end_line"]}]
    title = _DIGITS.sub("", str(packet.get("title", ""))).strip()
    return {
        "verdict": "confirmed",
        "assessment": f"Der Befund „{title}“ ist durch Fakten und Code belegt.",
        "claims": [claim] if claim["fact_ids"] or claim["spans"] else [],
        "responsibilities": list(packet.get("responsibilities") or []),
        "confidence": "medium",
        "suggested_fix": None,
    }
