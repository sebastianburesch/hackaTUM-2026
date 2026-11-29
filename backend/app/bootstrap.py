"""Composition root (Abschnitt 6, 20): the ONLY module that knows the concrete adapters.

``build_backend`` wires settings, metadata (Postgres or in-memory), CAS, blob cache, ToolRunner, git
hardening, rule catalog, language plugins, step registry (+ fixture stubs), LLM client and data sources.
API and worker get everything from here.
"""

import socket
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from functools import cached_property
from pathlib import Path
from typing import Any, Protocol

import structlog
from sqlalchemy import create_engine

from app.adapters.datasources import (
    epss,
    kev,
    osv,
    registry_go,
    registry_maven,
    registry_npm,
    registry_pypi,
)
from app.adapters.datasources.snapshots import SnapshottingDataPort
from app.adapters.filesystem.cas import FilesystemArtifactStore, FilesystemBlobCache
from app.adapters.git.cli_git import CliGit
from app.adapters.git.hardening import GitHardening, install_hardening
from app.adapters.git.mirror import MirrorManager, MirrorSource
from app.adapters.git.workspace import Workspace, janitor
from app.adapters.links.providers import RepoLinkProvider, RepoLocation
from app.adapters.llm.factory import create_llm_client
from app.adapters.memory.metadata import memory_metadata
from app.adapters.postgres.repositories import PgAdvisoryLocks, PgJobs, PgNotifier, postgres_metadata
from app.adapters.progress import BroadcastProgress, PgProgress, PgProgressFeed
from app.adapters.tools.registry import ToolRegistry
from app.adapters.tools.subprocess_runner import SubprocessToolRunner
from app.contracts.plugins import DataSource
from app.domain.models.rules import RuleCatalog
from app.pipeline.config import PipelineConfig, config_hash, load_pipeline_config
from app.pipeline.language import LanguageRegistry
from app.pipeline.registry import StepRegistry
from app.pipeline.rules import NonProductionFilter, load_non_production_filter, load_rule_catalog
from app.pipeline.stubs import FixtureSource
from app.ports.git import GitPort
from app.ports.metadata import AnalysisRecord, Metadata, NotFound, RepositoryRecord
from app.ports.services import DataSnapshotPort, LinkProvider, LlmClient, ProgressReporter
from app.ports.tools import ToolName, ToolRunner
from app.services.analyses import AnalysisService
from app.services.compare import CompareService
from app.services.forensics import ForensicsService
from app.services.origins import OriginService
from app.services.reads import AnalysisArtifacts
from app.settings import Settings, load_settings
from app.steps import all_language_plugins, all_steps

log = structlog.get_logger("bootstrap")


class ProgressFeed(Protocol):
    def subscribe(self, analysis_id: str, timeout_s: float) -> Any: ...


def collect_data_sources() -> dict[str, DataSource]:
    sources: dict[str, DataSource] = {}
    for module in (osv, epss, kev, registry_npm, registry_pypi, registry_maven, registry_go):
        for source in module.SOURCES:
            if source.id in sources:
                raise ValueError(f"duplicate data source id {source.id!r}")
            sources[source.id] = source
    return sources


@dataclass
class Backend:
    settings: Settings
    metadata: Metadata
    store: FilesystemArtifactStore
    blobs: FilesystemBlobCache
    tools: ToolRunner
    hardening: GitHardening
    config: PipelineConfig
    rules: RuleCatalog
    non_production: NonProductionFilter
    languages: LanguageRegistry
    registry: StepRegistry
    progress: ProgressReporter
    progress_feed: ProgressFeed
    mirrors: MirrorManager
    data_sources: dict[str, DataSource]
    llm: LlmClient
    config_hash: str
    service: AnalysisService
    artifacts: AnalysisArtifacts
    worker_id: str
    closers: list[Callable[[], None]] = field(default_factory=list)
    """Release external resources (LISTEN connection, DB pool) – called on worker shutdown and in tests."""

    def close(self) -> None:
        while self.closers:
            self.closers.pop()()

    def git(self, mirror: Path) -> GitPort:
        return CliGit(self.tools, mirror)

    def workspace(self, job_id: str, mirror: Path | None) -> Workspace:
        return Workspace(self.tools, self.settings.workspaces_dir, job_id, mirror)

    @cached_property
    def compare(self) -> CompareService:
        """Comparison of two snapshots of an analysis (synchronous, cached in-process)."""
        return CompareService(self.metadata.artifacts, self.store, self.rules, self._git_of, self._links_of)

    @cached_property
    def origins(self) -> OriginService:
        """Finding birth certificates (synchronous, cached in-process, CCR-0141)."""
        return OriginService(
            self.metadata.artifacts, self.store, self.metadata.findings, self._git_of, self._links_of
        )

    @cached_property
    def forensics(self) -> ForensicsService:
        """Erosion forensics on top of the finding origins (synchronous, cached in-process, CCR-0142)."""
        return ForensicsService(self.origins, self.metadata.artifacts, self.store, self.metadata.findings)

    def _repository_of(self, analysis: AnalysisRecord) -> RepositoryRecord | None:
        if analysis.repository_id is None:
            return None
        return self.metadata.projects.repository_by_id(analysis.repository_id)

    def _git_of(self, analysis: AnalysisRecord) -> GitPort | None:
        """The mirror of the analysed repository for the rename map, if it still exists."""
        repo = self._repository_of(analysis)
        if repo is None:
            return None
        mirror = self.mirrors.path_for(self.mirror_source(repo))
        return self.git(mirror) if (mirror / "HEAD").exists() else None

    def _links_of(self, analysis: AnalysisRecord) -> LinkProvider:
        repo = self._repository_of(analysis)
        return self.links({"": repo} if repo is not None else {})

    def links(self, repos: dict[str, RepositoryRecord]) -> LinkProvider:
        return RepoLinkProvider({key: RepoLocation(r.host, r.owner, r.repo) for key, r in repos.items()})

    def data_port(self) -> DataSnapshotPort:
        return SnapshottingDataPort(
            self.data_sources, self.store, self.metadata.data_snapshots, offline=self.settings.offline_mode
        )

    def cleanup_orphaned_workspaces(self) -> int:
        """Janitor at worker start (Abschnitt 8.4): delete workspaces whose job is no longer running."""
        root = self.settings.workspaces_dir
        active = []
        for directory in root.iterdir() if root.exists() else ():
            try:
                if self.metadata.jobs.get(directory.name).status in ("running", "cancel_requested"):
                    active.append(directory.name)
            except NotFound:  # unknown job ids are orphans as well
                continue
        return len(janitor(root, active))

    def mirror_source(self, repo: RepositoryRecord, local_path: str | None = None) -> MirrorSource:
        if local_path is not None and not self.settings.allow_local_sources:
            raise PermissionError("local repository sources are disabled (ALLOW_LOCAL_SOURCES)")
        token = (
            self.settings.github_token
            if repo.host == "github.com"
            else (self.settings.gitlab_token if "gitlab" in repo.host else None)
        )
        return MirrorSource(
            url=repo.repo_url, local_path=Path(local_path) if local_path else None, token=token
        )


def _tool_registry(settings: Settings) -> ToolRegistry:
    if settings.tool_registry is not None and settings.tool_registry.exists():
        return ToolRegistry.from_file(settings.tool_registry)
    return ToolRegistry.detect((ToolName.GIT, ToolName.SCC, ToolName.LIZARD, ToolName.DOT))


def build_backend(
    settings: Settings | None = None,
    *,
    metadata: Metadata | None = None,
    tools: ToolRunner | None = None,
    validate_tools: bool = False,
) -> Backend:
    settings = settings or load_settings()
    for directory in (
        settings.data_dir,
        settings.artifacts_dir,
        settings.repo_cache_dir,
        settings.workspaces_dir,
    ):
        directory.mkdir(parents=True, exist_ok=True)
    hardening = install_hardening(settings.git_hardening_dir or settings.data_dir / "git-hardening")

    step_cache_extra = None
    closers: list[Callable[[], None]] = []
    if metadata is None and settings.database_url:
        engine = create_engine(settings.database_url, pool_pre_ping=True, pool_size=5, max_overflow=5)
        metadata, step_cache_extra = postgres_metadata(engine, settings.psycopg_dsn or "")
        notifier = PgNotifier(engine)
        progress: ProgressReporter = PgProgress(notifier)
        feed: ProgressFeed = PgProgressFeed(settings.psycopg_dsn or "")
        lock = PgAdvisoryLocks(engine)
        assert isinstance(metadata.jobs, PgJobs)
        closers += [engine.dispose, metadata.jobs.close]
    else:
        metadata = metadata or memory_metadata()
        broadcast = BroadcastProgress()
        progress, feed, lock = broadcast, broadcast, None

    registry_file = _tool_registry(settings)
    if validate_tools:
        registry_file.validate()
    if tools is None:
        tools = SubprocessToolRunner(
            registry_file,
            allowed_roots=(
                settings.workspaces_dir,
                settings.repo_cache_dir,
                settings.rules_dir,
                *(settings.local_source_roots if settings.allow_local_sources else ()),
            ),
            scratch=settings.tool_scratch,
            git_env=hardening.env(),
            proxies=settings.http_proxy,
        )

    rules = load_rule_catalog(settings.rules_dir)
    overrides = {
        "stub_fixture": settings.pipeline_stub_fixture,
        "stub_fixture_system": settings.pipeline_stub_fixture_system,
    }
    config = load_pipeline_config(settings.pipeline_config, overrides)
    languages = LanguageRegistry(all_language_plugins())
    stub = FixtureSource(settings.fixtures_dir, config.stub_fixture) if config.stub_fixture else None
    system_stub = (
        FixtureSource(settings.fixtures_dir, config.stub_fixture_system)
        if config.stub_fixture_system
        else None
    )
    registry = StepRegistry(
        all_steps(), stub_source=stub, system_stub_source=system_stub, forced_stub_keys=config.stubs
    )
    tool_versions = {t.value: v for t in ToolName if (v := tools.version(t)) is not None}
    digest = config_hash(
        config,
        rules_version=rules.version,
        tool_versions=tool_versions,
        plugin_fingerprint=languages.fingerprint(),
    )
    store = FilesystemArtifactStore(settings.artifacts_dir)
    blobs = FilesystemBlobCache(
        settings.blob_cache_dir, on_put=step_cache_extra.record_blob if step_cache_extra is not None else None
    )
    mirrors = MirrorManager(
        tools, settings.repo_cache_dir, max_size_bytes=int(settings.max_repo_size_gb * 1024**3), lock=lock
    )
    llm = create_llm_client(
        settings.llm_provider,
        {
            "model": settings.llm_model,
            "model_cheap": settings.llm_model_cheap,
            "api_key": settings.llm_api_key,
            "base_url": settings.llm_base_url,
            "price_input_per_mtok_eur": settings.llm_price_input_per_mtok_eur,
            "price_output_per_mtok_eur": settings.llm_price_output_per_mtok_eur,
            "daily_budget_eur": settings.llm_daily_budget_eur,
            "llm_calls": metadata.llm_calls,
        },
    )
    service = AnalysisService(
        metadata,
        allowed_hosts=settings.allowed_git_hosts,
        max_repos_per_project=settings.max_repos_per_project,
        config_hash=digest,
        pipeline_version=config.pipeline_version,
    )
    worker_id = settings.worker_id or f"{socket.gethostname()}-{uuid.uuid4().hex[:8]}"
    log.info(
        "backend_ready",
        metadata="postgres" if settings.database_url else "memory",
        stubs=config.stub_fixture,
        steps=len(registry.real_step_ids),
        plugins=len(languages.plugins),
    )
    return Backend(
        settings=settings,
        metadata=metadata,
        store=store,
        blobs=blobs,
        tools=tools,
        hardening=hardening,
        config=config,
        rules=rules,
        non_production=load_non_production_filter(settings.rules_dir),
        languages=languages,
        registry=registry,
        progress=progress,
        progress_feed=feed,
        mirrors=mirrors,
        data_sources=collect_data_sources(),
        llm=llm,
        config_hash=digest,
        service=service,
        artifacts=AnalysisArtifacts(metadata, store),
        worker_id=worker_id,
        closers=closers,
    )
