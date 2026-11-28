"""``judge.module_labels`` (BE-23, optional) [POC]: module names (≤ 4 words) and one-sentence descriptions for
the module map.

Input per module: ID, folder name, its most important file paths, top type names (by incoming references in
``model.graph``) and endpoints – nothing else. Requests are batched [CA: ``rankingBatches``]: modules sorted by ID
are packed into batches up to a fixed size, each batch carrying only its own modules' inputs. Answers are validated
(name ≤ 4 words, every name word taken from the module's inputs or a list of general domain words; description one
sentence ≤ 25 words without numbers); invalid batches get one correction attempt, invalid labels fall back to the
folder name. ``ModuleInfo.name`` is never replaced – the label is an overlay.
"""

import re
from collections import Counter
from typing import ClassVar

from pydantic import Field, ValidationError

from app.contracts.stages import Scope, Stage
from app.domain.canonical import canonical_json
from app.domain.models.common import Provenance
from app.domain.models.graph import CodeGraph, EntityKind, ModuleInfo, ModulePartition
from app.domain.models.llm import LlmRequest, ModuleLabel, ModuleLabels
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult
from app.ports.services import LlmClient
from app.steps.judge._common import (
    MODULE_NAMING_TEMPLATE,
    MODULE_NAMING_TEMPLATE_VERSION,
    LabelOut,
    ModuleInput,
    ModuleLabelsOut,
    ModuleNamingPayload,
    instructions,
)

MAX_NAME_WORDS = 4
MAX_DESCRIPTION_WORDS = 25
GENERIC_WORDS = frozenset(
    [
        "api",
        "apis",
        "app",
        "application",
        "backend",
        "client",
        "cli",
        "common",
        "config",
        "configuration",
        "core",
        "data",
        "database",
        "domain",
        "frontend",
        "gateway",
        "infrastructure",
        "integration",
        "internal",
        "management",
        "messaging",
        "model",
        "models",
        "persistence",
        "platform",
        "portal",
        "reporting",
        "repository",
        "security",
        "server",
        "service",
        "services",
        "shared",
        "support",
        "test",
        "tests",
        "tooling",
        "ui",
        "user",
        "users",
        "util",
        "utilities",
        "web",
        "worker",
        "and",
        "of",
        "the",
        "for",
        "und",
        "der",
        "die",
        "das",
        "von",
        "für",
        "verwaltung",
        "kern",
        "daten",
        "dienst",
        "dienste",
        "schnittstelle",
        "benutzer",
        "konfiguration",
        "anwendung",
        "oberfläche",
        "werkzeuge",
        "bestellung",
        "bestellungen",
        "zahlung",
        "zahlungen",
        "kunde",
        "kunden",
        "lager",
        "versand",
        "bericht",
        "berichte",
        "auswertung",
        "order",
        "orders",
        "payment",
        "payments",
        "customer",
        "customers",
        "inventory",
        "shipping",
        "report",
        "reports",
        "billing",
        "auth",
        "authentication",
        "authorization",
        "notification",
        "notifications",
        "search",
        "admin",
    ]
)
_WORD = re.compile(r"[\wÄÖÜäöüß]+")
_DIGIT = re.compile(r"\d")


class ModuleLabelParams(StepParams):
    batch_max_chars: int = Field(default=4000, ge=500)
    max_output_tokens: int = Field(default=800, ge=100)
    max_paths: int = Field(default=5, ge=1)
    max_types: int = Field(default=8, ge=0)
    max_endpoints: int = Field(default=5, ge=0)


def fallback_label(module: ModuleInfo, locale: str) -> ModuleLabel:
    prefix = "Folder" if locale == "en" else "Ordner"
    return ModuleLabel(
        module_id=module.id,
        name=module.name,
        description=f"{prefix} {module.name}",
        provenance=Provenance.TEMPLATE,
    )


def module_inputs(
    partition: ModulePartition, graph: CodeGraph | None, params: ModuleLabelParams
) -> tuple[ModuleInput, ...]:
    files: dict[str, list[str]] = {}
    for file_id, module_id in sorted(partition.assignment.items()):
        files.setdefault(module_id, []).append(file_id.removeprefix("file:"))
    incoming: Counter[str] = Counter()
    types_by_path: dict[str, list[tuple[str, str]]] = {}
    endpoints_by_path: dict[str, list[str]] = {}
    if graph is not None:
        for edge in graph.edges:
            if edge.kind.value != "contains":
                incoming[edge.target] += 1
        for entity in graph.entities:
            if entity.span is None:
                continue
            if entity.kind in (EntityKind.CLASS, EntityKind.INTERFACE):
                types_by_path.setdefault(entity.span.path, []).append((entity.id, entity.name))
            elif entity.kind == EntityKind.ENDPOINT:
                endpoints_by_path.setdefault(entity.span.path, []).append(entity.name)
    result = []
    for module in partition.modules:
        paths = files.get(module.id, [])
        types = [t for p in paths for t in types_by_path.get(p, [])]
        types.sort(key=lambda t: (-incoming[t[0]], t[1]))
        endpoints = sorted({e for p in paths for e in endpoints_by_path.get(p, [])})
        ranked_paths = sorted(
            paths, key=lambda p: (-sum(incoming[t[0]] for t in types_by_path.get(p, [])), p)
        )
        result.append(
            ModuleInput(
                module_id=module.id,
                folder=module.name,
                paths=tuple(ranked_paths[: params.max_paths]) or module.root_paths[: params.max_paths],
                types=tuple(dict.fromkeys(name for _, name in types))[: params.max_types],
                endpoints=tuple(endpoints[: params.max_endpoints]),
            )
        )
    return tuple(result)


def batches(inputs: tuple[ModuleInput, ...], max_chars: int) -> list[tuple[ModuleInput, ...]]:
    """Deterministic packing by module ID; every batch holds at least one module."""
    result: list[tuple[ModuleInput, ...]] = []
    current: list[ModuleInput] = []
    size = 0
    for item in sorted(inputs, key=lambda m: m.module_id):
        length = len(canonical_json(item))
        if current and size + length > max_chars:
            result.append(tuple(current))
            current, size = [], 0
        current.append(item)
        size += length
    if current:
        result.append(tuple(current))
    return result


def _vocabulary(item: ModuleInput) -> str:
    return " ".join((item.module_id, item.folder, *item.paths, *item.types, *item.endpoints)).lower()


def check_label(label: LabelOut, item: ModuleInput) -> str | None:
    """Reason why a label is invalid, ``None`` if valid."""
    words = _WORD.findall(label.name)
    if not words or len(label.name.split()) > MAX_NAME_WORDS:
        return f"name of {item.module_id} must have 1 to {MAX_NAME_WORDS} words"
    vocabulary = _vocabulary(item)
    for word in words:
        lower = word.lower()
        if lower not in GENERIC_WORDS and lower not in vocabulary:
            return (
                f"name word {word!r} of {item.module_id} is neither in the module inputs nor a general term"
            )
    description = label.description.strip()
    if not description or len(description.split()) > MAX_DESCRIPTION_WORDS:
        return f"description of {item.module_id} must have 1 to {MAX_DESCRIPTION_WORDS} words"
    if len(re.findall(r"[.!?](\s|$)", description)) > 1:
        return f"description of {item.module_id} must be one sentence"
    if _DIGIT.search(description):
        return f"description of {item.module_id} must not contain numbers"
    return None


def _request(batch: tuple[ModuleInput, ...], locale: str, max_out: int, hint: str | None) -> LlmRequest:
    return LlmRequest(
        purpose="module_naming",
        template_id=MODULE_NAMING_TEMPLATE,
        template_version=MODULE_NAMING_TEMPLATE_VERSION,
        payload=ModuleNamingPayload(
            instructions=instructions(MODULE_NAMING_TEMPLATE, locale),
            locale=locale,
            modules=batch,
            correction_hint=hint,
        ),
        response_schema=ModuleLabelsOut,
        max_output_tokens=max_out,
    )


def label_batch(
    llm: LlmClient, batch: tuple[ModuleInput, ...], locale: str, max_out: int
) -> dict[str, LabelOut]:
    """Valid labels of one batch (module ID → label). At most one correction attempt; labels that stay invalid
    fall back to the folder name in the step."""
    by_id = {m.module_id: m for m in batch}
    valid: dict[str, LabelOut] = {}
    hint: str | None = None
    for _attempt in range(2):
        response = llm.complete_json(_request(batch, locale, max_out, hint))
        if response is None:
            break
        try:
            answer = ModuleLabelsOut.model_validate(response.content)
        except ValidationError as error:
            hint = f"schema violated: {error.errors()[0].get('msg', 'invalid')}"
            continue
        problems: list[str] = []
        for label in answer.labels:
            item = by_id.get(label.module_id)
            if item is None:
                problems.append(f"unknown module_id {label.module_id!r}")
            elif label.module_id not in valid:
                reason = check_label(label, item)
                if reason is None:
                    valid[label.module_id] = label
                else:
                    problems.append(reason)
        missing = [m for m in by_id if m not in valid]
        if not missing:
            break
        problems.extend(
            f"label for {m} missing or invalid" for m in missing if not any(m in p for p in problems)
        )
        hint = "; ".join(problems[:6])
    return valid


@register_step
class JudgeModuleLabelsStep(PipelineStep):
    id: ClassVar[str] = "judge.module_labels"
    module_id: ClassVar[str] = "be-23"
    stage = Stage.JUDGE
    scope = Scope.HEAD
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("model.modules",)
    optional_requires: ClassVar[tuple[str, ...]] = ("model.graph",)
    provides: ClassVar[tuple[str, ...]] = ("judge.module_labels",)
    optional: ClassVar[bool] = True
    Params: ClassVar[type[StepParams]] = ModuleLabelParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, ModuleLabelParams)
        partition = ctx.inputs.get("model.modules", ModulePartition)
        locale = ctx.run.locale
        llm_labels: dict[str, LabelOut] = {}
        if ctx.llm.enabled:
            inputs = module_inputs(partition, ctx.inputs.maybe("model.graph", CodeGraph), params)
            for batch in batches(inputs, params.batch_max_chars):
                llm_labels |= label_batch(ctx.llm, batch, locale, params.max_output_tokens)
        labels = tuple(
            ModuleLabel(
                module_id=m.id,
                name=llm_labels[m.id].name.strip(),
                description=llm_labels[m.id].description.strip(),
                provenance=Provenance.LLM,
            )
            if m.id in llm_labels
            else fallback_label(m, locale)
            for m in partition.modules
        )
        return StepResult(
            artifacts={"judge.module_labels": ModuleLabels(labels=labels)},
            message=f"{len(llm_labels)}/{len(labels)} LLM labels",
        )
