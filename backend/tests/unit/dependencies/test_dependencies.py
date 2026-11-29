import hashlib
import json
from dataclasses import replace
from pathlib import Path

import pytest

from app.adapters.tools.recorded import RecordedToolRunner
from app.domain.models.dependencies import DependencyInventory, ManifestIndex, Package
from app.domain.models.inventory import FileClass, FileInventory, InventoryFile, RepoProfile
from app.domain.models.views import DependenciesView
from app.ports.services import DataSnapshot
from app.ports.tools import ToolName
from app.steps.dependencies import Licenses, Outdated, ParseDependencies, ParseManifests, ViewDependencies
from tests.fixtures.repos.skeletons import VULN_DEPS
from tests.support import make_context, utc


@pytest.fixture
def vuln_deps(tmp_path):
    root = tmp_path / "checkout"
    files = []
    for path, source in sorted(VULN_DEPS.commits[0].changes.items()):
        assert isinstance(source, str)
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        data = source.encode()
        target.write_bytes(data)
        files.append(
            InventoryFile(
                path=path,
                blob=hashlib.sha1(data).hexdigest(),
                size=len(data),
                file_class=FileClass.CONFIG if "/" not in path else FileClass.SOURCE,
            )
        )
    return root, FileInventory(files=tuple(files))


def manifest_index(vuln_deps, tmp_path):
    root, inventory = vuln_deps
    step = ParseManifests()
    ctx = make_context(step, workdir=root, tmp=tmp_path, extra_inputs={"inventory.files": inventory})
    result = step.run(ctx, step.Params()).artifacts["deps.manifests"]
    assert isinstance(result, ManifestIndex)
    return result


def test_manifest_lines(vuln_deps, tmp_path):
    index = manifest_index(vuln_deps, tmp_path)
    manifest = next(item for item in index.manifests if item.ecosystem == "npm")
    assert [(dep.name, dep.line) for dep in manifest.declared] == [("lodash", 4), ("minimist", 5)]


def test_syft_sbom_is_joined_to_manifest_lines(vuln_deps, tmp_path):
    root, inventory = vuln_deps
    tools = RecordedToolRunner(
        Path(__file__).with_name("recordings"), {ToolName.SYFT: "1.46.0"}, {ToolName.SYFT: "vuln-deps"}
    )
    step = ParseDependencies()
    ctx = make_context(
        step, workdir=root, tmp=tmp_path, tools=tools, extra_inputs={"inventory.files": inventory}
    )
    result = step.run(ctx, step.Params()).artifacts["deps.inventory"]
    assert isinstance(result, DependencyInventory)
    direct = {item.name: item for item in result.packages if item.direct}
    assert direct["django"].manifest_line == 1
    assert direct["minimist"].manifest_line == 5
    assert direct["minimist"].version == "0.0.8"
    assert tools.invocations[0].extra_env["SYFT_GOLANG_USE_PACKAGES_LIB"] == "false"


def test_outdated_finding_and_offline_gap(vuln_deps, tmp_path):
    class RecordedRegistry:
        def get(self, source_id, query):
            name = query.model_dump()["name"]
            versions = {"lodash": "4.17.21", "minimist": "1.2.8", "django": "5.2.0"}
            content = json.dumps({"latest": versions[name]}).encode()
            return DataSnapshot(
                id="recorded",
                source=source_id,
                fetched_at=utc(2025, 1, 1),
                content_hash=hashlib.sha256(content).hexdigest(),
                content=content,
            )

        def used(self):
            return ()

    step = Outdated()
    manifests = manifest_index(vuln_deps, tmp_path)
    ctx = make_context(step, tmp=tmp_path, extra_inputs={"deps.manifests": manifests})
    online = step.run(replace(ctx, data=RecordedRegistry()), step.Params())
    assert len(online.findings) == 1
    finding = online.findings[0]
    assert finding.primary_span.path == "requirements.txt"
    assert finding.facts[0].value == 4
    offline = step.run(ctx, step.Params())
    assert offline.coverage and offline.coverage.status == "reduced"
    assert offline.metrics.repo_value("outdated_share") is None


def test_copyleft_marker_in_library(tmp_path):
    step = Licenses()
    packages = DependencyInventory(
        packages=(
            Package(
                ecosystem="npm",
                name="library",
                version="1.0.0",
                licenses=("AGPL-3.0-only",),
                manifest_path="package.json",
                manifest_line=4,
            ),
        )
    )
    ctx = make_context(
        step,
        tmp=tmp_path,
        extra_inputs={
            "deps.inventory": packages,
            "repo.profile": RepoProfile(repo_type="library", languages=()),
        },
    )
    result = step.run(ctx, step.Params())
    assert result.findings[0].rule_id == "LIC-001"
    assert result.findings[0].primary_span.start_line == 4


def test_dependencies_view_uses_inventory(tmp_path):
    step = ViewDependencies()
    inventory = DependencyInventory(packages=(Package(ecosystem="npm", name="lodash", version="4.17.15"),))
    ctx = make_context(step, tmp=tmp_path, extra_inputs={"deps.inventory": inventory})
    output = step.run(ctx, step.Params()).artifacts["view.dependencies"]
    assert isinstance(output, DependenciesView)
    assert output.packages == inventory.packages
