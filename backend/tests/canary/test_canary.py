"""Canary (Abschnitt 18.4) [MUSS]: analysing ``malicious`` executes no repository code.

After a full analysis no ``PWNED_*`` marker exists (temp dir, data dir incl. workspaces, tool HOME), symlinks are
plain text files, no submodule is fetched, the gitattributes filter never runs, nothing escapes the checkout.
Every module that adds a tool adapter must keep this test green."""

import tempfile
from pathlib import Path

import pytest

from app.contracts.artifacts import Key
from app.domain.models.findings import FindingList
from app.services.analyses import RepoInput
from tests.conftest import BackendFactory, drain

pytestmark = pytest.mark.slow  # runs nightly / on main and via `make canary` (Abschnitt 0.5)


def _markers(*roots: Path) -> set[Path]:
    found: set[Path] = set()
    for root in roots:
        if root.exists():
            found.update(p for p in root.rglob("PWNED_*"))
    return found


def test_checkout_is_inert(backend_factory: BackendFactory, fixture_repos: dict[str, Path]) -> None:
    backend = backend_factory()
    repo = backend.metadata.projects.add_repository(
        backend.metadata.projects.create("canary", {}).id,
        key="malicious",
        url="https://github.com/reposcope-fixtures/malicious",
        host="github.com",
        owner="reposcope-fixtures",
        repo="malicious",
        role="other",
    )
    mirror = backend.mirrors.ensure(backend.mirror_source(repo, str(fixture_repos["malicious"])))
    sha = backend.git(mirror).resolve("HEAD")
    workspace = backend.workspace("canary-checkout", mirror)
    try:
        with workspace.checkout(sha) as checkout:
            for link in ("link_passwd", "link_up"):
                path = checkout / link
                assert path.is_file() and not path.is_symlink(), link
            assert (checkout / "link_passwd").read_text() == "/etc/passwd"
            assert not (checkout / "evil").exists() or not any((checkout / "evil").iterdir())
            assert (checkout / "notes.txt").read_text() == "the evil filter must never run\n"
            assert (checkout / "gradlew").exists()
            assert not _markers(checkout)
    finally:
        workspace.cleanup()
    assert not (backend.settings.workspaces_dir / "canary-checkout").exists()


def test_full_analysis_runs_nothing(backend_factory: BackendFactory, fixture_repos: dict[str, Path]) -> None:
    backend = backend_factory()
    watched = (Path(tempfile.gettempdir()), backend.settings.data_dir, Path.home())
    before = {p for p in _markers(watched[0], watched[1])}
    project, _ = backend.service.create_project(
        "canary", [RepoInput(url="https://github.com/reposcope-fixtures/malicious", key="malicious")]
    )
    result = backend.service.request_analyses(
        project.id, local_paths={"malicious": str(fixture_repos["malicious"])}
    )
    assert drain(backend) == 1
    analysis = backend.metadata.analyses.get(result.analysis_ids[0])
    assert analysis.status == "succeeded", analysis.error
    assert backend.artifacts.get(analysis, Key.FINDINGS_ALL, FindingList) is not None
    after = _markers(watched[0], watched[1]) | {p for p in Path.home().glob("PWNED_*")}
    assert after - before == set(), f"repository code was executed: {sorted(after - before)}"
    assert not any(backend.settings.workspaces_dir.iterdir()), "workspace was not deleted"
