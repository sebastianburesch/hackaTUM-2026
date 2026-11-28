"""BE-18 acceptance (Steckbrief, lean mode): reachability stages and reproducible priorities on ``vuln-deps``,
visible "Datenstand", and the plaintext of the fixture secret never appears in any BE-18 artefact."""

import dataclasses
import hashlib
import importlib.util
import json
from pathlib import Path

import pytest
from pydantic import BaseModel

from app.adapters.git.cli_git import CliGit
from app.adapters.tools.recorded import RecordedToolRunner
from app.domain.canonical import canonical_json
from app.domain.models.analysis import VulnTable
from app.domain.models.common import CodeSpan, LineSpan
from app.domain.models.dependencies import DependencyInventory, Package
from app.domain.models.findings import FindingList
from app.domain.models.inventory import FileClass, FileInventory, InventoryFile
from app.domain.models.parse import ExternalPackageUsage, ExternalUsage
from app.domain.models.syntax import ImportRef, SyntaxFile, SyntaxIndex
from app.domain.models.views import SecurityView
from app.ports.services import DataSnapshot
from app.ports.tools import ToolName
from app.steps.security import SecurityViewStep, sast
from app.steps.security.config import SecurityConfig
from app.steps.security.deps import REACH_FACTOR, SecurityDeps, reachability
from app.steps.security.secrets import SecuritySecrets
from tests.fixtures.fixture_facts import tool_runner
from tests.fixtures.make_repos import build_repo
from tests.support import make_context, utc

RECORDINGS = Path(__file__).with_name("recordings")
SHA = "a" * 40


def _security_spec():  # make_repos.d is loaded by path, not as a package
    path = Path(__file__).parents[2] / "fixtures" / "make_repos.d" / "security.py"
    spec = importlib.util.spec_from_file_location("be18_fixture_repos", path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class RecordedData:
    """DataSnapshotPort replaying recorded OSV/EPSS/KEV responses (``recordings/data/<source>.json``)."""

    def __init__(self, overrides: dict[str, bytes] | None = None) -> None:
        self.overrides = overrides or {}
        self.snapshots: dict[str, DataSnapshot] = {}

    def get(self, source_id: str, query: BaseModel) -> DataSnapshot:
        content = self.overrides.get(source_id) or (RECORDINGS / "data" / f"{source_id}.json").read_bytes()
        snapshot = DataSnapshot(
            id=f"snap-{source_id}",
            source=source_id,
            fetched_at=utc(2026, 11, 28),
            content_hash=hashlib.sha256(content).hexdigest(),
            content=content,
        )
        self.snapshots[source_id] = snapshot
        return snapshot

    def used(self) -> tuple[DataSnapshot, ...]:
        return tuple(self.snapshots[k] for k in sorted(self.snapshots))


def vuln_deps_inputs(head: str) -> dict[str, BaseModel]:
    def span(path: str, line: int) -> CodeSpan:
        return CodeSpan.at(path, LineSpan(start_line=line, end_line=line), head)

    inventory = DependencyInventory(
        packages=(
            Package(
                ecosystem="npm",
                name="lodash",
                version="4.17.15",
                direct=True,
                manifest_path="package.json",
                manifest_line=4,
            ),
            Package(
                ecosystem="npm",
                name="minimist",
                version="0.0.8",
                direct=True,
                manifest_path="package.json",
                manifest_line=5,
            ),
            Package(
                ecosystem="pypi",
                name="django",
                version="1.11.0",
                direct=True,
                manifest_path="requirements.txt",
                manifest_line=1,
            ),
        )
    )
    usage = ExternalUsage(
        packages=(ExternalPackageUsage(ecosystem="npm", name="lodash", importers=(span("src/index.js", 1),)),)
    )
    return {"deps.inventory": inventory, "deps.external_usage": usage}


def test_deps_reachability_priority_and_data_snapshots(tmp_path):
    step = SecurityDeps()
    ctx = make_context(step, tmp=tmp_path, extra_inputs=vuln_deps_inputs("0" * 40))
    head = ctx.commit_sha
    ctx = make_context(step, tmp=tmp_path, extra_inputs=vuln_deps_inputs(head))
    data = RecordedData()
    result = step.run(dataclasses.replace(ctx, data=data), step.Params())
    table = result.artifacts["security.vulns"]
    assert isinstance(table, VulnTable)
    stages = {v.package: v.reachability for v in table.vulnerabilities}
    assert stages == {"lodash": "imported", "minimist": "declared", "django": "declared"}
    lodash = [v for v in table.vulnerabilities if v.package == "lodash"]
    assert {"CVE-2021-23337"} <= {a for v in lodash for a in v.aliases}
    assert all(
        v.manifest and v.manifest.path == "package.json" and v.manifest.start_line == 4 for v in lodash
    )
    assert all(v.importers[0].path == "src/index.js" for v in lodash)
    worst = max(lodash, key=lambda v: v.priority)
    expected = worst.cvss / 10 * (0.5 + 0.5 * (worst.epss or 0)) * REACH_FACTOR["imported"]
    assert worst.priority == pytest.approx(expected, abs=1e-6)
    # PYSEC/GHSA aliases of the same CVE are one advisory, never two
    django_ids = [v.osv_id for v in table.vulnerabilities if v.package == "django"]
    assert len(django_ids) == len(set(django_ids))
    assert table.data_snapshots == ("snap-epss", "snap-kev", "snap-osv")  # "Datenstand"
    rules = {f.entity_ids[0]: f.rule_id for f in result.findings}
    assert rules == {"dep:npm:lodash": "SEC-001", "dep:npm:minimist": "SEC-002", "dep:pypi:django": "SEC-002"}
    sec1 = next(f for f in result.findings if f.rule_id == "SEC-001")
    assert (
        sec1.severity.value == "high" and "4.18.0" in sec1.fix.text
    )  # highest minimal fix across advisories
    # reproducible: same snapshots → byte-identical artefact and findings
    again = step.run(dataclasses.replace(ctx, data=RecordedData()), step.Params())
    assert canonical_json(again.artifacts["security.vulns"]) == canonical_json(table)
    assert [f.fingerprint for f in again.findings] == [f.fingerprint for f in result.findings]
    # KEV raises the priority by 1.5
    kev = json.dumps({"kev": ["CVE-2021-23337"], "catalog_version": "x", "date_released": None}).encode()
    boosted = step.run(dataclasses.replace(ctx, data=RecordedData({"kev": kev})), step.Params())
    hit = next(
        v for v in boosted.artifacts["security.vulns"].vulnerabilities if "CVE-2021-23337" in v.aliases
    )
    base = next(v for v in table.vulnerabilities if v.osv_id == hit.osv_id)
    assert hit.kev and hit.priority == pytest.approx(base.priority * 1.5, abs=1e-5)
    # third stage: an affected symbol imported by name
    package = Package(ecosystem="pypi", name="PyYAML", version="5.3")
    importer = CodeSpan.at("app/loader.py", LineSpan(start_line=3, end_line=3), head)
    syntax = SyntaxIndex(
        files=(
            SyntaxFile(
                path="app/loader.py",
                blob="b",
                language="python",
                tier="broad",
                plugin_id="py",
                imports=(
                    ImportRef(
                        raw="from yaml import load",
                        specifier="yaml",
                        span=LineSpan(start_line=3, end_line=3),
                        names=("load",),
                    ),
                ),
            ),
        )
    )
    usage = ExternalUsage(
        packages=(ExternalPackageUsage(ecosystem="pypi", name="yaml", importers=(importer,)),)
    )
    assert reachability(package, {"load"}, usage, syntax).stage == "symbol_reached"
    assert reachability(package, {"full_load"}, usage, syntax).stage == "imported"
    # offline: gap instead of error, null instead of 0
    offline = step.run(ctx, step.Params())
    assert offline.artifacts["security.vulns"].vulnerabilities == ()
    assert offline.metrics.repo_value("vuln_count") is None
    assert offline.coverage and "OSV" in offline.coverage.reason


@pytest.fixture(scope="module")
def leaks_repo(tmp_path_factory):
    module = _security_spec()
    root = tmp_path_factory.mktemp("security-leaks")
    git_dir = build_repo(module.SPECS[0], root)
    scratch = root / "scratch"
    scratch.mkdir()
    git = CliGit(tool_runner((root, scratch), scratch), git_dir)
    head = git.resolve("HEAD")
    checkout = root / "checkout"
    files = []
    for entry in git.ls_tree(head):
        data = git.read_blob(entry.blob, 1 << 20)
        (checkout / entry.path).parent.mkdir(parents=True, exist_ok=True)
        (checkout / entry.path).write_bytes(data)
        files.append(
            InventoryFile(path=entry.path, blob=entry.blob, size=len(data), file_class=FileClass.SOURCE)
        )
    return module.FIXTURE_SECRET, git, git_dir, head, checkout, FileInventory(files=tuple(files))


def at_head(ctx, head):
    return dataclasses.replace(
        ctx,
        analysis=dataclasses.replace(ctx.analysis, head_sha=head),
        snapshot=ctx.snapshot.model_copy(update={"sha": head}),
    )


def test_secrets_sast_config_and_no_plaintext_in_any_artefact(leaks_repo, tmp_path, monkeypatch):
    secret, git, git_dir, head, checkout, inventory = leaks_repo
    versions = {ToolName.GITLEAKS: "8.30.1", ToolName.OPENGREP: "1.33.1", ToolName.TRIVY: "0.76.2"}
    tools = RecordedToolRunner(RECORDINGS, versions, dict.fromkeys(versions, "security-leaks"))
    outputs: list[BaseModel] = []

    secrets_step = SecuritySecrets()
    ctx = at_head(make_context(secrets_step, tmp=tmp_path / "s", tools=tools), head)
    secrets = secrets_step.run(dataclasses.replace(ctx, git=git, mirror=git_dir), secrets_step.Params())
    leaks = {(f.primary_span.path, f.primary_span.commit_sha[:7]): f for f in secrets.findings}
    assert {path for path, _ in leaks} == {"app/settings.py", "deploy/keystore.p12"}
    token = next(f for f in secrets.findings if f.primary_span.path == "app/settings.py")
    assert token.severity.value == "critical" and "nur noch in der Historie" in token.title
    assert token.primary_span.commit_sha != head  # first commit, not HEAD
    assert secrets.metrics.repo_value("secret_in_head_count") == 1  # only the keystore is still in HEAD
    args = tools.invocations[-1].args
    assert "--redact" in args and args[args.index("--log-opts") + 1] == head
    outputs += [FindingList(findings=secrets.findings), secrets.metrics]

    monkeypatch.setattr(sast, "RULE_PACK", tmp_path / "pack" / "opengrep-rules")
    for folder in ("python/lang", "python/requests", "python/django", "dockerfile/security"):
        (sast.RULE_PACK / folder).mkdir(parents=True)
    sast_step = sast.SecuritySast()
    manifests = {"deps.manifests": _manifests()}
    ctx = make_context(
        sast_step,
        tmp=tmp_path / "g",
        tools=tools,
        workdir=checkout,
        extra_inputs={"inventory.files": inventory, **manifests},
    )
    found = sast_step.run(at_head(ctx, head), sast_step.Params())
    configs = [Path(a).name for a in tools.invocations[-1].args if "opengrep-rules" in a]
    assert configs == ["lang", "requests"]  # framework folders only when the framework is declared
    assert [(f.rule_id, f.primary_span.path, f.primary_span.start_line) for f in found.findings] == [
        ("SEC-004", "app/loader.py", 12)
    ]
    assert "CWE-78" in found.findings[0].summary
    assert found.metrics.repo_value("sast_low_confidence_count") == 1
    outputs += [FindingList(findings=found.findings), found.metrics]

    config_step = SecurityConfig()
    ctx = make_context(
        config_step,
        tmp=tmp_path / "c",
        tools=tools,
        workdir=checkout,
        extra_inputs={"inventory.files": inventory},
    )
    config = config_step.run(at_head(ctx, head), config_step.Params())
    assert [(f.rule_id, f.severity.value, f.primary_span.path) for f in config.findings] == [
        ("SEC-005", "high", "Dockerfile")
    ]
    assert config.metrics.repo_value("misconfig_count") == 2
    outputs += [FindingList(findings=config.findings), config.metrics]

    view_step = SecurityViewStep()
    ranked = FindingList(
        findings=tuple(
            sorted(secrets.findings + found.findings + config.findings, key=lambda f: f.fingerprint)
        )
    )
    ctx = make_context(
        view_step,
        tmp=tmp_path / "v",
        extra_inputs={"security.vulns": VulnTable(vulnerabilities=()), "findings.ranked_input": ranked},
    )
    view = view_step.run(ctx, view_step.Params()).artifacts["view.security"]
    assert (
        isinstance(view, SecurityView)
        and len(view.secrets) == 2
        and len(view.sast) == 1
        and len(view.config) == 1
    )
    outputs.append(view)

    for model in outputs:
        assert secret.encode() not in canonical_json(model)
        assert secret[4:].encode() not in canonical_json(model)


def _manifests():
    from app.domain.models.dependencies import DeclaredDependency, Manifest, ManifestIndex

    return ManifestIndex(
        manifests=(
            Manifest(
                path="requirements.txt",
                ecosystem="pypi",
                declared=(
                    DeclaredDependency(name="pyyaml", version_spec="==5.3", line=1),
                    DeclaredDependency(name="requests", version_spec="==2.31.0", line=2),
                ),
            ),
        )
    )
