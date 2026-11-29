"""Model architecture from file roles, declarations and the modular graph."""

import configparser
import json
import re
import tomllib
from collections import Counter, defaultdict
from math import sqrt
from pathlib import Path
from typing import Literal, cast

import yaml
from pydantic import Field

from app.domain.algorithms.fas import minimum_feedback_arc_set
from app.domain.algorithms.graph import longest_path_layering
from app.domain.ids import path_of
from app.domain.models.architecture import (
    ArchitectureModel,
    ArchitectureStyle,
    DerivedLayer,
    LayerRule,
    ModuleApi,
    ModuleRole,
    StyleCandidate,
)
from app.domain.models.common import Layer
from app.domain.models.graph import CodeGraph, Edge, EdgeKind, Entity, EntityKind, ModulePartition
from app.domain.models.inventory import FileInventory
from app.domain.models.syntax import SyntaxFile, SyntaxIndex
from app.pipeline.context import StepContext
from app.pipeline.step import StepParams

STYLES = Path(__file__).resolve().parents[3] / "rules/architecture/styles.yaml"
DEPENDENCIES = frozenset({EdgeKind.IMPORTS, EdgeKind.REFERENCES})
REQUIRED_ROLES = {
    "layered": {"presentation", "application", "persistence"},
    "hexagonal": {"infrastructure", "application", "domain"},
    "clean": {"infrastructure", "application", "domain"},
    "feature_sliced": {"feature", "shared"},
    "mvc": {"presentation", "application", "domain"},
    "modular_monorepo": {"package", "public_api"},
}
LAYER_SEGMENTS = {
    Layer.PRESENTATION: frozenset(
        [
            "web",
            "rest",
            "controller",
            "controllers",
            "endpoint",
            "endpoints",
            "view",
            "views",
            "page",
            "pages",
            "component",
            "components",
        ]
    ),
    Layer.APPLICATION: frozenset(["service", "services", "usecase", "usecases", "application"]),
    Layer.PERSISTENCE: frozenset(["repository", "repositories", "repo", "dao", "persistence"]),
    Layer.DOMAIN: frozenset(["domain", "model", "models", "entity", "entities"]),
    Layer.INFRASTRUCTURE: frozenset(["infra", "infrastructure", "adapter", "adapters"]),
    Layer.SHARED: frozenset(["shared", "common", "core"]),
}
LAYER_HINTS = {segment: layer for layer, segments in LAYER_SEGMENTS.items() for segment in segments}


class ArchitectureParams(StepParams):
    minimum_layer_files: int = Field(default=10, ge=1)
    api_min_share: float = Field(default=0.75, ge=0, le=1)
    minimum_style_fit: float = Field(default=0.25, ge=0, le=1)
    project_rules: tuple[LayerRule, ...] = ()


def file_dependencies(graph: CodeGraph) -> tuple[Edge, ...]:
    return tuple(
        edge
        for edge in graph.edges
        if edge.kind in DEPENDENCIES
        and edge.weight > 0
        and graph.entity_index[edge.source].kind is EntityKind.FILE
        and graph.entity_index[edge.target].kind is EntityKind.FILE
    )


def find_layer(file: Entity, syntax: dict[str, SyntaxFile], ctx: StepContext) -> Layer | None:
    path = path_of(file.id)
    if path is None:
        return file.layer
    parsed = syntax.get(path)
    plugin = ctx.languages.best_for(path)
    if plugin is not None and parsed is not None and (hint := plugin.layer_hint(path, parsed)):
        return hint
    if file.layer is not None:
        return file.layer
    return next((LAYER_HINTS[p] for p in reversed(path.lower().split("/")[:-1]) if p in LAYER_HINTS), None)


def api_paths(root: str) -> str | None:
    parts = root.split("/")
    match = next((index for index, part in enumerate(parts) if part in {"api", "public_api"}), None)
    return "/".join(parts[: match + 1]) if match is not None else None


def module_apis(partition: ModulePartition, edges: tuple[Edge, ...]) -> tuple[ModuleApi, ...]:
    paths: dict[str, set[str]] = defaultdict(set)
    foreign: defaultdict[str, float] = defaultdict(float)
    public: defaultdict[str, float] = defaultdict(float)
    for file, module in partition.assignment.items():
        if root := api_paths(path_of(file) or ""):
            paths[module].add(root)
    for edge in edges:
        source, target = partition.assignment.get(edge.source), partition.assignment.get(edge.target)
        if source is None or target is None or source == target or target not in paths:
            continue
        foreign[target] += edge.weight
        if api_paths(path_of(edge.target) or "") in paths[target]:
            public[target] += edge.weight
    return tuple(
        ModuleApi(
            module_id=module, api_paths=tuple(sorted(roots)), api_share=public[module] / foreign[module]
        )
        for module, roots in sorted(paths.items())
        if foreign[module] > 0
    )


def config_rules(
    ctx: StepContext, inventory: FileInventory | None
) -> tuple[tuple[str, ...], list[LayerRule]]:
    paths = []
    rules: list[LayerRule] = []
    for item in inventory.files if inventory else ():
        name = item.path.rsplit("/", 1)[-1]
        if name not in {
            ".dependency-cruiser.json",
            ".dependency-cruiser.js",
            ".dependency-cruiser.cjs",
            ".dependency-cruiser.mjs",
            ".importlinter",
            "pyproject.toml",
            "setup.cfg",
        }:
            continue
        if name.startswith(".dependency-cruiser") and name != ".dependency-cruiser.json":
            paths.append(item.path)
            continue
        if item.size > 512 * 1024 or "symlink" in item.reasons:
            continue
        try:
            raw = (
                ctx.git.read_blob(item.blob, 512 * 1024).decode(errors="replace")
                if ctx.git
                else ctx.read_source(item.path, 512 * 1024).decode(errors="replace")
            )
            if name == ".dependency-cruiser.json":
                paths.append(item.path)
                document = json.loads(raw)
                for item_rule in document.get("forbidden", []):
                    a = item_rule.get("from", {}).get("path", "").removeprefix("^").rstrip("/")
                    b = item_rule.get("to", {}).get("path", "").removeprefix("^").rstrip("/")
                    # Only literal prefixes are executable as comparisons.
                    if re.fullmatch(r"[\w/-]+", a) and re.fullmatch(r"[\w/-]+", b):
                        rules.append(
                            LayerRule(
                                source="path:" + a, target="path:" + b, allowed=False, origin="explicit"
                            )
                        )
            else:
                if name == "pyproject.toml":
                    tool = tomllib.loads(raw).get("tool", {})
                    config = tool.get("importlinter")
                    if not isinstance(config, dict):
                        continue
                    contracts = config.get("contracts", [])
                else:
                    ini = configparser.ConfigParser(interpolation=None)
                    ini.read_string(raw)
                    if not any(section.startswith("importlinter") for section in ini.sections()):
                        continue
                    contracts = [
                        ini[section] for section in ini.sections() if section.startswith("importlinter:")
                    ]
                paths.append(item.path)
                for contract in contracts:
                    if contract.get("type") == "forbidden":
                        origin = package_prefixes(contract.get("source_modules"))
                        target = package_prefixes(contract.get("forbidden_modules"))
                        rules.extend(
                            LayerRule(
                                source="package:" + a, target="package:" + b, allowed=False, origin="explicit"
                            )
                            for a in origin
                            for b in target
                        )
        except (OSError, ValueError, AttributeError, TypeError, RecursionError, configparser.Error):
            continue
    return tuple(sorted(set(paths))), rules


def package_prefixes(value: object) -> tuple[str, ...]:
    items = value.split() if isinstance(value, str) else value if isinstance(value, list) else []
    return tuple(
        item.replace(".", "/") for item in items if isinstance(item, str) and re.fullmatch(r"[\w.]+", item)
    )


def structural_role(style: str, node: Entity, layers: dict[str, Layer]) -> str | None:
    path = path_of(node.id) or ""
    segments = path.split("/")[:-1]
    if style == "feature_sliced":
        if any(segment in {"shared", "common", "core"} for segment in segments):
            return "shared"
        return "feature" if "features" in segments else None
    if style == "modular_monorepo":
        if api_paths(path):
            return "public_api"
        return "package" if {"packages", "services"} & set(segments) else None
    layer = layers.get(node.id)
    return layer.value if layer is not None else None


def conformance(
    roles: dict[str, str], allowed: dict[str, list[str]], edges: tuple[Edge, ...], assignment: dict[str, str]
) -> float | None:
    total = compliant = 0.0
    for edge in edges:
        a, b = roles.get(edge.source), roles.get(edge.target)
        if a is None or b is None:
            continue
        if a == b:
            if a in {"feature", "package"} and assignment.get(edge.source) != assignment.get(edge.target):
                total += edge.weight
            continue
        total += edge.weight
        if b in allowed[a]:
            compliant += edge.weight
    return compliant / total if total else None


def make_architecture(
    ctx: StepContext, graph: CodeGraph, modules: ModulePartition, params: ArchitectureParams
) -> ArchitectureModel:
    files = graph.entities_of_kind(EntityKind.FILE)
    syntax = ctx.inputs.maybe("syntax.files", SyntaxIndex)
    inventory = ctx.inputs.maybe("inventory.files", FileInventory)
    by_path = syntax.by_path() if syntax is not None else {}
    layers = {file.id: layer for file in files if (layer := find_layer(file, by_path, ctx)) is not None}
    paths, explicit = config_rules(ctx, inventory)
    if syntax is not None and any(
        ref.specifier.startswith("com.tngtech.archunit") for file in syntax.files for ref in file.imports
    ):
        paths = (*paths, "ArchUnit imports")
    edges = file_dependencies(graph)
    templates: dict[str, dict[str, list[str]]] = yaml.safe_load(STYLES.read_text())
    choices = []
    role_maps = {}
    total_loc = sum(int(file.attributes.get("code_lines", 0)) for file in files)
    for candidate, allowed in templates.items():
        roles = {
            file.id: role for file in files if (role := structural_role(candidate, file, layers)) in allowed
        }
        covered = sum(int(file.attributes.get("code_lines", 0)) for file in files if file.id in roles)
        coverage = covered / total_loc if total_loc else len(roles) / max(len(files), 1)
        has_roles = REQUIRED_ROLES[candidate] <= set(roles.values())
        fraction = (conformance(roles, allowed, edges, modules.assignment) or 0.0) if has_roles else 0.0
        role_maps[candidate] = roles
        choices.append(
            StyleCandidate(
                style=cast(ArchitectureStyle, candidate),
                conformance=fraction,
                coverage=coverage,
                fit=fraction * sqrt(coverage),
            )
        )
    choices.sort(key=lambda x: (-x.fit, x.style))
    best = choices[0]
    project = [rule.model_copy(update={"origin": "project"}) for rule in params.project_rules]
    source: Literal["project", "explicit", "template"] = (
        "project" if project else "explicit" if explicit else "template"
    )
    detected_apis = module_apis(modules, edges)
    if best.fit >= params.minimum_style_fit and best.fit > 0:
        allowed = templates[best.style]
        rules = [
            LayerRule(source=a, target=b, allowed=b in destinations, origin="template")
            for a, destinations in allowed.items()
            for b in allowed
            if a != b or a in {"feature", "package"}
        ]
        by_module: dict[str, Counter[str]] = defaultdict(Counter)
        for file, role in role_maps[best.style].items():
            if module := modules.assignment.get(file):
                by_module[module][role] += 1
        module_roles = tuple(
            ModuleRole(module_id=module, role=min(counts, key=lambda v: (-counts[v], v)))
            for module, counts in sorted(by_module.items())
        )
        return ArchitectureModel(
            style=best.style,
            confidence=best.fit,
            alternatives=tuple(choices[:3]),
            roles=module_roles,
            file_layers=layers,
            layer_order=tuple(Layer(role) for role in allowed if role in Layer._value2member_map_),
            rules=tuple(project + explicit + rules),
            rule_source=source,
            explicit_configs=paths,
            module_apis=detected_apis,
        )
    ids = {module.id for module in modules.modules}
    aggregated = [
        (edge.source, edge.target, edge.weight)
        for edge in graph.edges
        if edge.source in ids and edge.target in ids and edge.kind in DEPENDENCIES
    ]
    cuts = set(minimum_feedback_arc_set(ids, aggregated))
    derived = longest_path_layering(ids, (arc for arc in aggregated if arc[:2] not in cuts))
    removed = tuple(
        edge.id for edge in graph.edges if edge.kind in DEPENDENCIES and (edge.source, edge.target) in cuts
    )
    return ArchitectureModel(
        style="derived",
        confidence=0.0,
        alternatives=tuple(choices[:3]),
        file_layers=layers,
        rules=tuple(project + explicit),
        rule_source="derived" if source == "template" else source,
        explicit_configs=paths,
        module_apis=detected_apis,
        derived_layers=tuple(
            DerivedLayer(module_id=module, level=level) for module, level in sorted(derived.items())
        ),
        against_dominant_direction=removed,
    )
