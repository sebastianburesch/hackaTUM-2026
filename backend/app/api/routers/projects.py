"""Projects, repositories and analysis requests (Abschnitt 16.1)."""

from fastapi import APIRouter, Query, status

from app.api.deps import BackendDep
from app.api.dto import (
    AnalysisRequest,
    AnalysisRequestOut,
    AnalysisSummaryOut,
    ProjectIn,
    ProjectOut,
    ProjectPatch,
    RepoIn,
    RepositoryOut,
)
from app.bootstrap import Backend
from app.comparison import presets
from app.domain.models.comparison import ComparePreset
from app.ports.metadata import ProjectRecord
from app.services.analyses import RepoInput

router = APIRouter(tags=["projects"])


def _project_out(backend: Backend, project: ProjectRecord) -> ProjectOut:
    repos = list(backend.metadata.projects.repositories(project.id))
    keys = {r.id: r.key for r in repos}
    latest = []
    for repo in repos:
        record = backend.metadata.analyses.latest_succeeded(project.id, repo.id)
        if record is not None:
            latest.append(AnalysisSummaryOut.of(record, repo.key))
    system = backend.metadata.analyses.latest_succeeded(project.id, None)
    if system is not None and len(repos) > 1:
        latest.append(AnalysisSummaryOut.of(system, None))
    running = [
        a for a in backend.metadata.analyses.list_for_project(project.id) if a.status in ("queued", "running")
    ]
    latest.extend(AnalysisSummaryOut.of(a, keys.get(a.repository_id or "")) for a in running)
    return ProjectOut.of(project, repos, latest)


@router.get("/projects", response_model=list[ProjectOut])
def list_projects(backend: BackendDep, include_archived: bool = False) -> list[ProjectOut]:
    return [_project_out(backend, p) for p in backend.metadata.projects.list_projects(include_archived)]


@router.post("/projects", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
def create_project(body: ProjectIn, backend: BackendDep) -> ProjectOut:
    project, _ = backend.service.create_project(
        body.name, [RepoInput(r.url, r.key, r.role) for r in body.repos]
    )
    return _project_out(backend, project)


@router.get("/projects/{pid}", response_model=ProjectOut)
def get_project(pid: str, backend: BackendDep) -> ProjectOut:
    return _project_out(backend, backend.metadata.projects.get(pid))


@router.patch("/projects/{pid}", response_model=ProjectOut)
def patch_project(pid: str, body: ProjectPatch, backend: BackendDep) -> ProjectOut:
    project = backend.metadata.projects.update(
        pid, name=body.name, settings=body.settings, archived=body.archived
    )
    return _project_out(backend, project)


@router.delete("/projects/{pid}", status_code=status.HTTP_204_NO_CONTENT)
def delete_project(pid: str, backend: BackendDep) -> None:
    backend.metadata.projects.delete(pid)


@router.post("/projects/{pid}/repos", response_model=RepositoryOut, status_code=status.HTTP_201_CREATED)
def add_repo(pid: str, body: RepoIn, backend: BackendDep) -> RepositoryOut:
    return RepositoryOut.of(backend.service.add_repository(pid, RepoInput(body.url, body.key, body.role)))


@router.delete("/projects/{pid}/repos/{key}", status_code=status.HTTP_204_NO_CONTENT)
def remove_repo(pid: str, key: str, backend: BackendDep) -> None:
    backend.metadata.projects.remove_repository(pid, key)


@router.post(
    "/projects/{pid}/analyses", response_model=AnalysisRequestOut, status_code=status.HTTP_202_ACCEPTED
)
def request_analyses(pid: str, body: AnalysisRequest, backend: BackendDep) -> AnalysisRequestOut:
    result = backend.service.request_analyses(pid, repo_key=body.repo_key, ref=body.ref, sha=body.sha)
    return AnalysisRequestOut(
        job_ids=list(result.job_ids),
        analysis_ids=list(result.analysis_ids),
        system_job_id=result.system_job_id,
        system_analysis_id=result.system_analysis_id,
        deduplicated=list(result.deduplicated),
    )


@router.get("/projects/{pid}/analyses", response_model=list[AnalysisSummaryOut])
def list_analyses(
    pid: str,
    backend: BackendDep,
    repo_key: str | None = None,
    kind: str | None = Query(default=None, pattern="^(repo|system)$"),
) -> list[AnalysisSummaryOut]:
    repos = {r.id: r.key for r in backend.metadata.projects.repositories(pid)}
    repository_id = backend.metadata.projects.repository(pid, repo_key).id if repo_key else None
    records = backend.metadata.analyses.list_for_project(pid, repository_id=repository_id, kind=kind)
    return [AnalysisSummaryOut.of(a, repos.get(a.repository_id or "")) for a in records]


@router.get("/projects/{pid}/compare-presets", response_model=list[ComparePreset])
def compare_presets(pid: str, backend: BackendDep, repo_key: str | None = None) -> list[ComparePreset]:
    """Presets come from BE-26 (``app.comparison.presets``); empty until BE-26 is implemented."""
    repos = list(backend.metadata.projects.repositories(pid))
    repo = next((r for r in repos if r.key == repo_key), repos[0] if len(repos) == 1 else None)
    if repo is None:
        return list(presets(None, None))
    mirror = backend.mirrors.path_for(backend.mirror_source(repo))
    latest = backend.metadata.analyses.latest_succeeded(pid, repo.id)
    git = backend.git(mirror) if (mirror / "HEAD").exists() else None
    return list(presets(git, latest.commit_sha if latest else None))
