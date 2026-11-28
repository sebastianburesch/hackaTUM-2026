"""BE-23 · acceptance (Abschnitt 26): without a key a complete result with text blocks and visible previews; with
the mock provider valid answers appear, invalid ones (invented number, unknown fact ID) are discarded after one
correction attempt, the second run makes 0 new calls, and the finding order is the same with and without LLM.
Plus one check per adapter/step (recorded HTTP response for Anthropic, module labels). No network anywhere."""

import dataclasses
import json
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from app.adapters.llm.anthropic import AnthropicClient
from app.adapters.llm.factory import create_llm_client
from app.adapters.llm.governed import GovernedLlmClient
from app.adapters.llm.mock import MockLlmClient, default_response
from app.adapters.llm.null import NullLlmClient
from app.adapters.memory.metadata import memory_metadata
from app.domain.models.common import Provenance
from app.domain.models.llm import (
    EvidencePacketSet,
    JudgeCandidates,
    JudgementSet,
    LlmPreviewSet,
    LlmRawSet,
    ModuleLabels,
)
from app.domain.models.views import LlmUsageView
from app.pipeline.step import NoParams, PipelineStep, StepParams
from app.ports.services import LlmClient
from app.steps.judge.llm import JudgeLlmParams, JudgeLlmStep
from app.steps.judge.module_labels import JudgeModuleLabelsStep, ModuleLabelParams
from app.steps.judge.packets import JudgePacketsStep, PacketParams
from app.steps.judge.select import JudgeSelectStep, SelectParams
from app.steps.judge.usage import LlmUsageViewStep, UsageParams
from app.steps.judge.validate import JudgeValidateStep
from tests.support import make_context

FIXTURE = "layered-java"


def run(
    step: PipelineStep, params: StepParams, tmp: Path, extra: Mapping[str, BaseModel], llm: LlmClient
) -> dict[str, BaseModel]:
    ctx = dataclasses.replace(make_context(step, FIXTURE, tmp=tmp, extra_inputs=extra), llm=llm)
    return dict(step.run(ctx, params).artifacts)


def chain(
    tmp: Path, llm: LlmClient, *, upstream: Mapping[str, BaseModel] | None = None
) -> dict[str, BaseModel]:
    out: dict[str, BaseModel] = dict(upstream or {})
    if not upstream:
        out |= run(JudgeSelectStep(), SelectParams(), tmp / "select", out, llm)
        out |= run(JudgePacketsStep(), PacketParams(), tmp / "packets", out, llm)
    out |= run(JudgeLlmStep(), JudgeLlmParams(), tmp / "llm", out, llm)
    out |= run(JudgeValidateStep(), NoParams(), tmp / "validate", out, llm)
    out |= run(LlmUsageViewStep(), UsageParams(), tmp / "usage", out, llm)
    return out


def test_without_key_text_blocks_and_previews(tmp_path: Path) -> None:
    assert isinstance(
        create_llm_client("anthropic", {"model": None, "base_url": None, "api_key": ""}), NullLlmClient
    )
    out = chain(tmp_path, NullLlmClient())
    candidates = out["judge.candidates"]
    packets = out["judge.packets"]
    judgements = out["judge.judgements"]
    previews = out["judge.previews"]
    usage = out["view.llm_usage"]
    assert isinstance(candidates, JudgeCandidates) and isinstance(packets, EvidencePacketSet)
    assert isinstance(judgements, JudgementSet) and isinstance(previews, LlmPreviewSet)
    assert isinstance(usage, LlmUsageView)
    assert candidates.fingerprints and len(packets.packets) == len(candidates.fingerprints)
    for packet in packets.packets:  # closed packets with numbered excerpts of at most 60 lines
        assert [f.ref for f in packet.facts] == [f"F{i}" for i in range(1, len(packet.facts) + 1)]
        assert sum(s.end_line - s.start_line + 1 for s in packet.snippets) <= 60
    assert set(judgements.judgements) == set(candidates.fingerprints)
    assert all(j.provenance == Provenance.TEMPLATE and j.text for j in judgements.judgements.values())
    assert [p.fingerprint for p in previews.previews] == list(candidates.fingerprints)
    first = previews.previews[0]
    assert first.model == "claude-opus-5-5" and first.estimated_cost_eur > 0
    assert first.request["system"].startswith("You are a software architecture reviewer") and "packet" in first.request["data"]
    assert not usage.usage.enabled and usage.usage.calls == 0
    assert usage.usage.preview_estimated_cost_eur > 0


def test_mock_provider_validates_corrects_caches_and_never_reorders(tmp_path: Path) -> None:
    baseline = chain(tmp_path / "null", NullLlmClient())
    packets = baseline["judge.packets"]
    assert isinstance(packets, EvidencePacketSet) and len(packets.packets) >= 3
    invented, fixed_after_hint = packets.packets[0].fingerprint, packets.packets[1].fingerprint

    def responder(schema: str, data: dict[str, Any]) -> dict[str, Any] | str:
        answer = default_response(schema, data)
        fp = data["packet"]["fingerprint"]
        if fp == invented:  # invents a number in both attempts → rejected, text block stays
            answer["assessment"] = "Die Klasse hat 4711 Methoden."
        elif fp == fixed_after_hint and data["correction_hint"] is None:
            answer["claims"] = [{"text": "Belegt.", "fact_ids": ["F99"], "spans": []}]
        return answer

    mock = MockLlmClient(responder)
    calls = memory_metadata().llm_calls
    client = GovernedLlmClient(mock, model="mock-1", calls=calls)
    upstream = {k: baseline[k] for k in ("judge.candidates", "judge.packets")}
    out = chain(tmp_path / "llm", client, upstream=upstream)
    judgements, raw, usage = out["judge.judgements"], out["judge.raw"], out["view.llm_usage"]
    assert isinstance(judgements, JudgementSet) and isinstance(raw, LlmRawSet)
    assert isinstance(usage, LlmUsageView)

    assert judgements.judgements[invented].provenance == Provenance.TEMPLATE
    assert "4711" in judgements.rejected[invented] and "correction" in judgements.rejected[invented]
    fixed = judgements.judgements[fixed_after_hint]
    assert fixed.provenance == Provenance.LLM and fixed_after_hint not in judgements.rejected
    assert fixed.claims[0].fact_ids == (
        packets.packets[1].facts[0].fact_id,
    )  # F1 resolved to the real fact ID
    retried = {r.fingerprint for r in raw.results if r.retried}
    assert retried == {invented, fixed_after_hint}
    assert usage.usage.enabled and usage.usage.rejected == 1 and usage.usage.calls == len(packets.packets)
    assert len(mock.calls) == len(packets.packets) + 2  # one correction attempt each for the two bad answers
    assert all(r.valid for r in calls.recent())

    calls_before = client.provider_calls
    again = chain(tmp_path / "again", client, upstream=upstream)
    assert client.provider_calls == calls_before  # second run: 0 new calls (prompt-hash cache)
    again_view = again["view.llm_usage"]
    assert isinstance(again_view, LlmUsageView) and again_view.usage.cached_calls == again_view.usage.calls

    # The judge never changes the deterministic selection/order (Abschnitt 2.4).
    with_llm = run(JudgeSelectStep(), SelectParams(), tmp_path / "sel", {}, client)["judge.candidates"]
    assert with_llm == baseline["judge.candidates"]


def test_anthropic_adapter_with_recorded_response() -> None:
    sent: dict[str, Any] = {}
    recorded = {
        "id": "msg_01",
        "type": "message",
        "role": "assistant",
        "model": "claude-opus-5-5",
        "stop_reason": "end_turn",
        "content": [{"type": "text", "text": json.dumps({"labels": []})}],
        "usage": {"input_tokens": 120, "cache_read_input_tokens": 30, "output_tokens": 15},
    }

    def transport(url: str, headers: Mapping[str, str], body: bytes, timeout: float) -> tuple[int, bytes]:
        sent.update(url=url, headers=dict(headers), body=json.loads(body))
        return 200, json.dumps(recorded).encode()

    client = create_llm_client("anthropic", {"api_key": "test-key", "transport": transport, "model": None})
    assert (
        isinstance(client, GovernedLlmClient) and client.model_for("finding_judgement") == "claude-opus-5-5"
    )
    completion = AnthropicClient("test-key", transport=transport).complete(
        model="claude-opus-5-5",
        system="SYSTEM",
        user='{"x":1}',
        schema={"type": "object"},
        schema_name="module_naming",
        max_output_tokens=350,
    )
    assert sent["url"] == "https://api.anthropic.com/v1/messages"
    assert sent["headers"]["x-api-key"] == "test-key" and sent["headers"]["anthropic-version"]
    body = sent["body"]
    assert body["model"] == "claude-opus-5-5" and "temperature" not in body
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert body["messages"] == [{"role": "user", "content": '{"x":1}'}]
    assert completion.content == {"labels": []}
    assert (completion.input_tokens, completion.output_tokens) == (150, 15)


def test_module_labels_llm_overlay_with_folder_fallback(tmp_path: Path) -> None:
    def responder(schema: str, data: dict[str, Any]) -> dict[str, Any] | str:
        answer = default_response(schema, data)
        for label in answer["labels"]:
            if label["module_id"] == "module:payment":
                label["name"] = "Quantum Blockchain Engine"  # words not in the inputs → fallback
        return answer

    client = GovernedLlmClient(MockLlmClient(responder), model="mock-1")
    out = run(JudgeModuleLabelsStep(), ModuleLabelParams(batch_max_chars=600), tmp_path, {}, client)
    labels = {lbl.module_id: lbl for lbl in out["judge.module_labels"].labels}  # type: ignore[attr-defined]
    assert labels["module:order"].provenance == Provenance.LLM and labels["module:order"].name == "Order"
    assert labels["module:payment"].provenance == Provenance.TEMPLATE
    assert (
        labels["module:payment"].name == "payment"
        and labels["module:payment"].description == "Folder payment"
    )
    null = run(JudgeModuleLabelsStep(), ModuleLabelParams(), tmp_path / "null", {}, NullLlmClient())
    assert isinstance(null["judge.module_labels"], ModuleLabels)
    assert all(lbl.provenance == Provenance.TEMPLATE for lbl in null["judge.module_labels"].labels)
