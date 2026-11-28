"""Blob-level parsing for stage 2 (Abschnitt 12.5 phase B): collecting uncached blobs across all snapshots
and parsing them, locally or as ``parse_blobs`` fan-out jobs."""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Protocol

from app.contracts.plugins import LanguagePlugin
from app.domain.models.common import Tier
from app.domain.models.syntax import SyntaxFile
from app.pipeline.cache import blob_cache_key
from app.pipeline.language import LanguageRegistry
from app.ports.git import GitPort
from app.ports.services import BlobCache


@dataclass(frozen=True)
class BlobTask:
    plugin_id: str
    blob: str
    path: str
    """A representative path for the blob (determines ``parse_variant``)."""
    variant: str
    cache_key: str


def universal_syntax_file(path: str, blob: str, language: str | None) -> SyntaxFile:
    """File without plugin: tier ``universal`` with empty fields (Abschnitt 12.6)."""
    return SyntaxFile(path=path, blob=blob, language=language or "unknown", tier=Tier.UNIVERSAL)


def parse_with_plugin(plugin: LanguagePlugin, path: str, data: bytes, blob: str) -> SyntaxFile:
    parsed = plugin.parse(path, data)
    if parsed.blob != blob:
        parsed = parsed.model_copy(update={"blob": blob})
    if parsed.plugin_id != plugin.id or parsed.plugin_version != plugin.version:
        parsed = parsed.model_copy(update={"plugin_id": plugin.id, "plugin_version": plugin.version})
    return parsed


def collect_blob_tasks(
    git: GitPort,
    languages: LanguageRegistry,
    blobs: BlobCache,
    shas: Iterable[str],
    max_file_bytes: int,
) -> tuple[BlobTask, ...]:
    """Distinct, uncached (plugin, blob, variant) combinations over all snapshots (sorted, deterministic)."""
    tasks: dict[str, BlobTask] = {}
    for sha in shas:
        for entry in git.ls_tree(sha):
            if entry.is_symlink or entry.is_submodule or entry.size > max_file_bytes:
                continue
            plugin = languages.best_for(entry.path)
            if plugin is None:
                continue
            variant = plugin.parse_variant(entry.path)
            key = blob_cache_key(plugin, entry.blob, variant)
            if key in tasks or blobs.get(key) is not None:
                continue
            tasks[key] = BlobTask(plugin.id, entry.blob, entry.path, variant, key)
    return tuple(tasks[k] for k in sorted(tasks))


def run_blob_tasks(
    tasks: Sequence[BlobTask],
    git: GitPort,
    languages: LanguageRegistry,
    blobs: BlobCache,
    max_file_bytes: int,
) -> tuple[int, int]:
    """Parse tasks locally into the blob cache. Returns (parsed, failed). Failures are not cached; the
    ``parse.syntax`` step retries them and records them in ``coverage.parse``."""
    parsed = failed = 0
    for task in tasks:
        if blobs.get(task.cache_key) is not None:
            continue
        plugin = languages.get(task.plugin_id)
        try:
            data = git.read_blob(task.blob, max_file_bytes)
            result = parse_with_plugin(plugin, task.path, data, task.blob)
        except Exception:
            failed += 1
            continue
        blobs.put(task.cache_key, plugin.id, result.model_dump_json().encode("utf-8"))
        parsed += 1
    return parsed, failed


class BlobPrefetch(Protocol):
    """Parses ``tasks`` into the blob cache (locally or via ``parse_blobs`` child jobs)."""

    def __call__(self, tasks: Sequence[BlobTask]) -> None: ...
