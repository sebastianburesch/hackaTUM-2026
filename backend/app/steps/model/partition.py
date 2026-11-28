"""Structural partitions with language and source-root boundaries."""

import posixpath
from collections import Counter, defaultdict
from dataclasses import dataclass

from pydantic import Field

from app.domain.ids import file_id, module_id
from app.domain.models.graph import ModuleInfo
from app.domain.models.inventory import FileInventory, RepoProfile
from app.domain.models.syntax import SyntaxIndex
from app.pipeline.language import LanguageRegistry
from app.pipeline.step import StepParams


class PartitionParams(StepParams):
    split_share: float = Field(default=0.35, gt=0, le=1)
    dominant_share: float = Field(default=0.9, gt=0, le=1)
    band_min: int = Field(default=8, ge=1)
    band_max: int = Field(default=30, ge=1)
    misplaced_share: float = Field(default=0.7, gt=0, le=1)


@dataclass(frozen=True)
class StructuralPartition:
    modules: tuple[ModuleInfo, ...]
    assignment: dict[str, str]
    reason: str
    depth: int | None


def scope_root(path: str, profile: RepoProfile | None) -> tuple[str, str]:
    if profile:
        roots = [root.root for root in profile.subsystems if path.startswith(root.root + "/")]
        if roots:
            most_specific = max(roots, key=lambda root: (len(root), root))
            pieces = most_specific.split("/")
            if "src" in pieces:
                index = pieces.index("src")
                if pieces[index + 1 : index + 3] in (["main", "java"], ["test", "java"]):
                    return "/".join([*pieces[: index + 1], "java"]), most_specific
                if pieces[index + 1 : index + 3] in (["main", "kotlin"], ["test", "kotlin"]):
                    return "/".join([*pieces[: index + 1], "kotlin"]), most_specific
            return most_specific, most_specific
    pieces = path.split("/")[:-1]
    if "src" in pieces:
        index = pieces.index("src")
        layout = pieces[index + 1 : index + 3]
        if len(layout) == 2 and layout[0] in {"main", "test"}:
            return "/".join(pieces[: index + 1] + layout[1:]), "/".join(pieces[: index + 3])
        root = "/".join(pieces[: index + 1])
        return root, root
    if len(pieces) > 1 and pieces[0] in {"packages", "apps", "services"}:
        root = "/".join(pieces[:2])
        return root, root
    return "", ""


def keys_for_group(
    files: dict[str, tuple[str, ...]], params: PartitionParams
) -> tuple[dict[str, tuple[str, ...]], str, int]:
    width = max(map(len, files.values()), default=0)
    common: tuple[str, ...] = ()
    for depth in range(1, width + 1):
        counts = Counter(key[:depth] for key in files.values() if len(key) >= depth)
        if not counts:
            break
        prefix, count = min(counts.items(), key=lambda row: (-row[1], row[0]))
        if count / len(files) < params.dominant_share:
            break
        common = prefix
    prefixes = {
        path: key[len(common) :] if key[: len(common)] == common else key for path, key in files.items()
    }

    def assign(path_keys: dict[str, tuple[str, ...]], depth: int) -> dict[str, tuple[str, ...]]:
        return {path: key[:depth] for path, key in path_keys.items()}

    result = assign(prefixes, 1)
    for _ in range(width):
        groups = Counter(result.values())
        active = {
            prefix
            for prefix, count in groups.items()
            if count / len(files) > params.split_share
            and len({key[: len(prefix) + 1] for path, key in prefixes.items() if result[path] == prefix}) > 1
        }
        if not active:
            break
        result = {
            path: prefixes[path][: len(prefix) + 1] if prefix in active else prefix
            for path, prefix in result.items()
        }
    count = len(set(result.values()))
    if params.band_min <= count <= params.band_max:
        return result, "dominant prefix and large-module split", max(map(len, result.values()), default=0)

    choices = [assign(prefixes, depth) for depth in range(1, width + 1)]
    in_band = [item for item in choices if params.band_min <= len(set(item.values())) <= params.band_max]
    if in_band:
        best = min(
            in_band,
            key=lambda item: (
                sum(count == 1 for count in Counter(item.values()).values()),
                max(map(len, item.values())),
            ),
        )
        return best, "adapted depth to the target module count", max(map(len, best.values()), default=0)
    return (
        result,
        "kept structural groups outside the target module count",
        max(map(len, result.values()), default=0),
    )


def partition(
    inventory: FileInventory,
    syntax: SyntaxIndex | None,
    profile: RepoProfile | None,
    code: dict[str, int],
    registry: LanguageRegistry,
    params: PartitionParams,
) -> StructuralPartition:
    parsed = syntax.by_path() if syntax else {}
    by_group: dict[tuple[str, str], dict[str, tuple[str, ...]]] = defaultdict(dict)
    for item in inventory.analyzed():
        file = parsed.get(item.path)
        language = (file.language if file else None) or item.language or "unknown"
        group, root = scope_root(item.path, profile)
        plugin = registry.best_for(item.path) if file else None
        suggested = plugin.module_key(item.path, file) if plugin is not None and file is not None else None
        if language in {"java", "kotlin"} and file and file.package:
            key = tuple(file.package.split("."))
        elif suggested:
            root_parts = tuple(root.split("/")) if root else ()
            key = suggested[len(root_parts) :] if suggested[: len(root_parts)] == root_parts else suggested
        else:
            directory = posixpath.dirname(item.path)
            relative = directory.removeprefix(root + "/") if root else directory
            key = tuple(relative.split("/")) if relative and relative != root else ()
        by_group[(language, group)][item.path] = key

    bucket: dict[tuple[str, str, tuple[str, ...]], list[str]] = defaultdict(list)
    reasons = []
    depths = []
    for (language, group), files in sorted(by_group.items()):
        assignments, reason, depth = keys_for_group(files, params)
        reasons.append(reason)
        depths.append(depth)
        for path, key in assignments.items():
            bucket[(language, group, key)].append(path)
    labels = Counter("/".join(key) or "app" for _, _, key in bucket)
    feature_groups: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for language, group, key in bucket:
        if key:
            feature_groups[key[-1]].add((language, group))
    assignment: dict[str, str] = {}
    modules = []
    for (language, group, key), paths in sorted(bucket.items()):
        name = "/".join(key) if key else "app"
        ident = module_id(name if labels[name] == 1 else f"{language}:{group or '.'}:{name}")
        modules.append(
            ModuleInfo(
                id=ident,
                name=name,
                language=language,
                subsystem=group or None,
                root_paths=tuple(sorted({posixpath.dirname(path) or "." for path in paths})),
                file_count=len(paths),
                code_lines=sum(code.get(path, 0) for path in paths),
                feature_group=key[-1] if key and len(feature_groups[key[-1]]) > 1 else None,
            )
        )
        assignment.update({file_id(path): ident for path in paths})
    return StructuralPartition(
        modules=tuple(sorted(modules, key=lambda item: item.id)),
        assignment=dict(sorted(assignment.items())),
        reason="; ".join(sorted(set(reasons))) if reasons else "no analyzed files",
        depth=max(depths, default=None),
    )
