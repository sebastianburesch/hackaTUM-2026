"""EX-02 acceptance: the fixture findings export as schema-valid SARIF 2.1.0 with stable fingerprints."""

import json
from pathlib import Path

import jsonschema

from app.contracts.artifacts import Key
from app.contracts.plugins import RenderAssets
from app.domain.models.findings import FindingList
from app.domain.models.report import Report
from app.domain.models.views import MethodologyView
from app.renderers.sarif import SarifContext, SarifRenderer
from tests.support import BACKEND_DIR, load_fixture_artifacts

SCHEMA = BACKEND_DIR / "tests" / "fixtures" / "sarif-2.1.0.schema.json"


def test_fixture_findings_export_as_valid_sarif(tmp_path: Path) -> None:
    a = load_fixture_artifacts("layered-java", [Key.REPORT, Key.FINDINGS_ALL, Key.VIEW_METHODOLOGY])
    report, findings, method = a[Key.REPORT], a[Key.FINDINGS_ALL], a[Key.VIEW_METHODOLOGY]
    assert isinstance(report, Report) and isinstance(findings, FindingList)
    assert isinstance(method, MethodologyView)
    renderer = SarifRenderer(SarifContext(findings.findings, method.rules, "https://reposcope.example"))

    first = renderer.render(report, RenderAssets(theme={}), tmp_path / "a")
    sarif = json.loads(first.path.read_text("utf-8"))
    jsonschema.validate(sarif, json.loads(SCHEMA.read_text("utf-8")))

    run = sarif["runs"][0]
    assert sarif["version"] == "2.1.0" and run["tool"]["driver"]["name"] == "RepoScope"
    rules = run["tool"]["driver"]["rules"]
    results = run["results"]
    assert len(results) == len(findings.findings)
    assert [r["partialFingerprints"]["reposcope/v1"] for r in results[:5]] == list(report.top_findings[:5])
    assert {r["partialFingerprints"]["reposcope/v1"] for r in results} == {
        f.fingerprint for f in findings.findings
    }
    for result in results:
        assert rules[result["ruleIndex"]]["id"] == result["ruleId"]
        location = result["locations"][0]["physicalLocation"]
        assert not location["artifactLocation"]["uri"].startswith("/")
        assert location["region"]["startLine"] >= 1
    top = results[0]
    assert top["ruleId"] == "ARCH-001" and top["level"] == "error" and top["properties"]["rank"] == 1
    assert rules[top["ruleIndex"]]["helpUri"] == "https://reposcope.example/methodology#rule-ARCH-001"
    # canonical output: same input → byte-identical file
    assert (
        renderer.render(report, RenderAssets(theme={}), tmp_path / "b").path.read_bytes()
        == first.path.read_bytes()
    )
