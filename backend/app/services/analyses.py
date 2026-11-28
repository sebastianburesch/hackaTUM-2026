"""Application service: projects, repositories, analysis/comparison/export requests (Abschnitt 3.5, 16.1).

Used by the API and by worker handlers (``refresh_check``). Contains validation and job orchestration, no
analysis logic. All inputs are validated before they reach git (Abschnitt 8.1).
"""

import hashlib
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from app.domain.repo_url import (
    InvalidRepoUrl,
    default_repo_key,
    is_sha,
    parse_repo_url,
    validate_repo_key,
)
from app.ports.metadata import (
    AnalysisRecord,
    Conflict,
    ExportRecord,
    JobRecord,
    Metadata,
    NotFound,
    ProjectRecord,
    RepoRole,
    RepositoryRecord,
)

ROLES: frozenset[str] = frozenset({"frontend", "backend", "library", "service", "monorepo", "other"})
EXPORT_JOB_TYPES = {
    "pptx": "export_pptx",
    "sarif": "export_sarif",
    "report_html": "export_report",
    "report_pdf": "export_report",
    "report_md": "export_report",
}


class ValidationFailed(ValueError):
    def __init__(self, message: str, field_name: str | None = None) -> None:
        super().__init__(message)
        self.field_name = field_name


@dataclass(frozen=True)
class RepoInput:
    url: str
    key: str | None = None
    role: str | None = None


@dataclass(frozen=True)
class AnalysisRequestResult:
    job_ids: tuple[str, ...]
    analysis_ids: tuple[str, ...]
    system_job_id: str | None
    system_analysis_id: str | None
    deduplicated: tuple[str, ...] = field(default_factory=tuple)
    """Analysis IDs that already existed for the requested SHA (no new job)."""


def system_key(parts: Sequence[tuple[str, str]]) -> str:
    """sha256 over the sorted (repository key, commit SHA) pairs (Abschnitt 10, BE-27)."""
    text = "|".join(f"{key}:{sha}" for key, sha in sorted(parts))
    return hashlib.sha256(text.encode()).hexdigest()


class AnalysisService:
    def __init__(
        self,
        metadata: Metadata,
        *,
        allowed_hosts: frozenset[str],
        max_repos_per_project: int,
        config_hash: str,
        pipeline_version: str,
    ) -> None:
        self._m = metadata
        self._hosts = allowed_hosts
        self._max_repos = max_repos_per_project
        self._config_hash = config_hash
        self._pipeline_version = pipeline_version

    @property
    def config_hash(self) -> str:
        return self._config_hash

    # --- projects & repositories ---------------------------------------------------------------------
    def _parse_repo(self, item: RepoInput, taken_keys: set[str]) -> tuple[str, str, str, str, str, RepoRole]:
        try:
            parsed = parse_repo_url(item.url, self._hosts)
        except InvalidRepoUrl as exc:
            raise ValidationFailed(str(exc), "url") from exc
        key = item.key or default_repo_key(parsed)
        try:
            validate_repo_key(key)
        except ValueError as exc:
            raise ValidationFailed(str(exc), "key") from exc
        if key in taken_keys:
            raise ValidationFailed(f"repository key {key!r} is used twice", "key")
        role = item.role or "other"
        if role not in ROLES:
            raise ValidationFailed(f"role must be one of {sorted(ROLES)}", "role")
        taken_keys.add(key)
        return key, parsed.url, parsed.host, parsed.owner, parsed.repo, role  # type: ignore[return-value]

    def create_project(
        self, name: str, repos: Sequence[RepoInput]
    ) -> tuple[ProjectRecord, list[RepositoryRecord]]:
        if not name.strip():
            raise ValidationFailed("project name must not be empty", "name")
        if not repos:
            raise ValidationFailed("a project needs at least one repository", "repos")
        if len(repos) > self._max_repos:
            raise ValidationFailed(f"at most {self._max_repos} repositories per project", "repos")
        keys: set[str] = set()
        parsed = [self._parse_repo(r, keys) for r in repos]
        if len({p[1] for p in parsed}) != len(parsed):
            raise ValidationFailed("the same repository URL is listed twice", "repos")
        project = self._m.projects.create(name.strip(), {})
        records = [
            self._m.projects.add_repository(project.id, key=k, url=u, host=h, owner=o, repo=r, role=role)
            for k, u, h, o, r, role in parsed
        ]
        return project, records

    def add_repository(self, project_id: str, item: RepoInput) -> RepositoryRecord:
        existing = self._m.projects.repositories(project_id)
        if len(existing) >= self._max_repos:
            raise ValidationFailed(f"at most {self._max_repos} repositories per project", "repos")
        key, url, host, owner, repo, role = self._parse_repo(item, {r.key for r in existing})
        try:
            return self._m.projects.add_repository(
                project_id, key=key, url=url, host=host, owner=owner, repo=repo, role=role
            )
        except Conflict as exc:
            raise ValidationFailed(str(exc), "url") from exc

    # --- analyses -----------------------------------------------------------------------------------
    def request_analyses(
        self,
        project_id: str,
        *,
        repo_key: str | None = None,
        ref: str | None = None,
        sha: str | None = None,
        local_paths: dict[str, str] | None = None,
    ) -> AnalysisRequestResult:
        """Create analyses and ``analyze`` jobs; with several repos and no ``repo_key`` also a ``system`` job.
        A 40-character SHA is deduplicated immediately against succeeded analyses (Abschnitt 3.5).

        ``local_paths`` (repo key → fixture path) is honoured by workers only with ``ALLOW_LOCAL_SOURCES``."""
        self._m.projects.get(project_id)
        if sha is not None and not is_sha(sha):
            raise ValidationFailed("sha must be a 40-character lowercase hex SHA", "sha")
        if ref is not None and (
            not ref or ref.startswith("-") or len(ref) > 200 or any(c in ref for c in " \t\n:~^?*[\\")
        ):
            raise ValidationFailed("invalid ref", "ref")
        repos = (
            [self._m.projects.repository(project_id, repo_key)]
            if repo_key
            else list(self._m.projects.repositories(project_id))
        )
        if not repos:
            raise ValidationFailed("the project has no repositories", "repoKey")

        job_ids: list[str] = []
        analysis_ids: list[str] = []
        deduplicated: list[str] = []
        parts: dict[str, str] = {}
        for repo in repos:
            if sha is not None:
                existing = self._m.analyses.find_succeeded(repo.id, sha, self._config_hash)
                if existing is not None:
                    analysis_ids.append(existing.id)
                    deduplicated.append(existing.id)
                    parts[repo.key] = existing.id
                    continue
            dedupe_key = f"analyze:{repo.id}:{sha or ref or 'HEAD'}:{self._config_hash}"
            active = self._m.jobs.find_active(dedupe_key)
            if active is not None:
                job_ids.append(active.id)
                analysis_ids.append(str(active.payload["analysis_id"]))
                parts[repo.key] = str(active.payload["analysis_id"])
                continue
            analysis = self._m.analyses.create(
                project_id=project_id,
                repository_id=repo.id,
                kind="repo",
                config_hash=self._config_hash,
                pipeline_version=self._pipeline_version,
                ref=ref,
                commit_sha=sha,
            )
            payload: dict[str, object] = {
                "analysis_id": analysis.id,
                "repository_id": repo.id,
                "ref": ref,
                "sha": sha,
            }
            if local_paths and repo.key in local_paths:
                payload["local_path"] = local_paths[repo.key]
            job = self._m.jobs.enqueue("analyze", payload, dedupe_key=dedupe_key)
            if job.payload.get("analysis_id") != analysis.id:
                self._m.analyses.set_status(
                    analysis.id,
                    "cancelled",
                    {"reason": "deduplicated", "analysis_id": job.payload.get("analysis_id")},
                )
                analysis_ids.append(str(job.payload["analysis_id"]))
            else:
                self._m.analyses.set_job(analysis.id, job.id)
                analysis_ids.append(analysis.id)
            job_ids.append(job.id)
            parts[repo.key] = analysis_ids[-1]

        system_job_id = system_analysis_id = None
        if repo_key is None and len(repos) > 1:
            system = self._m.analyses.create(
                project_id=project_id,
                repository_id=None,
                kind="system",
                config_hash=self._config_hash,
                pipeline_version=self._pipeline_version,
            )
            job = self._m.jobs.enqueue(
                "system",
                {"analysis_id": system.id, "project_id": project_id, "parts": dict(sorted(parts.items()))},
                depends_on=job_ids,
            )
            self._m.analyses.set_job(system.id, job.id)
            system_job_id, system_analysis_id = job.id, system.id
        return AnalysisRequestResult(
            job_ids=tuple(job_ids),
            analysis_ids=tuple(analysis_ids),
            system_job_id=system_job_id,
            system_analysis_id=system_analysis_id,
            deduplicated=tuple(deduplicated),
        )

    def request_robustness_check(self, analysis_id: str) -> JobRecord:
        analysis = self._m.analyses.get(analysis_id)
        if analysis.status != "succeeded":
            raise ValidationFailed("only succeeded analyses can be checked", "analysisId")
        return self._m.jobs.enqueue(
            "robustness_check", {"analysis_id": analysis_id}, dedupe_key=f"robustness:{analysis_id}"
        )

    def request_judgement(self, analysis_id: str, fingerprint: str) -> JobRecord:
        self._m.analyses.get(analysis_id)
        if self._m.findings.get(analysis_id, fingerprint) is None:
            raise NotFound(f"finding {fingerprint}")
        return self._m.jobs.enqueue(
            "judge_finding",
            {"analysis_id": analysis_id, "fingerprint": fingerprint},
            dedupe_key=f"judge:{analysis_id}:{fingerprint}",
        )

    # --- comparisons & exports ------------------------------------------------------------------------
    def request_comparison(
        self,
        project_id: str,
        base: AnalysisRecord,
        head: AnalysisRecord,
        *,
        preset: str | None,
        depends_on: Sequence[str] = (),
    ) -> tuple[str, str]:
        existing = self._m.comparisons.find(base.id, head.id, self._config_hash)
        if existing is not None and existing.status in ("queued", "running", "succeeded"):
            return existing.id, ""
        comparison = self._m.comparisons.create(
            project_id=project_id,
            base_analysis_id=base.id,
            head_analysis_id=head.id,
            config_hash=self._config_hash,
            preset=preset,
        )
        job = self._m.jobs.enqueue("compare", {"comparison_id": comparison.id}, depends_on=list(depends_on))
        return comparison.id, job.id

    def request_export(
        self,
        export_type: str,
        *,
        analysis_id: str | None = None,
        comparison_id: str | None = None,
    ) -> ExportRecord:
        if export_type not in EXPORT_JOB_TYPES:
            raise ValidationFailed(f"type must be one of {sorted(EXPORT_JOB_TYPES)}", "type")
        if comparison_id is not None and export_type in ("sarif", "report_md"):
            raise ValidationFailed("comparisons export as pptx, report_html or report_pdf", "type")
        if analysis_id is not None and self._m.analyses.get(analysis_id).status != "succeeded":
            raise ValidationFailed("the analysis has not succeeded", "analysisId")
        export = self._m.exports.create(
            analysis_id=analysis_id, comparison_id=comparison_id, export_type=export_type, job_id=None
        )
        job_type: Literal["export_pptx", "export_sarif", "export_report"] = EXPORT_JOB_TYPES[export_type]  # type: ignore[assignment]
        self._m.jobs.enqueue(
            job_type,
            {
                "export_id": export.id,
                "type": export_type,
                "analysis_id": analysis_id,
                "comparison_id": comparison_id,
            },
        )
        return export
