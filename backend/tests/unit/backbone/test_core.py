"""Unit tests for backbone building blocks (determinism, security, contracts)."""

import sys
from pathlib import Path

import pytest
from hypothesis import given
from hypothesis import strategies as st

from app.adapters.links.providers import RepoLinkProvider, RepoLocation
from app.adapters.tools.registry import ToolEntry, ToolRegistry
from app.adapters.tools.subprocess_runner import SubprocessToolRunner, sanitized_environment
from app.domain.canonical import canonical_json, gzip_deterministic, round_half_up
from app.domain.contracts import UNKNOWN_BASE, normalize_route
from app.domain.determinism import HeadClock, hash_sample, step_seed
from app.domain.fingerprint import code_anchor, fingerprint, normalize_code_line, structural_anchor
from app.domain.grading import score
from app.domain.ids import author_id, edge_id, normalize_email
from app.domain.models.common import CodeSpan, Dimension, Grade, Severity
from app.domain.models.scores import GradingConfig, ScoringInput
from app.domain.repo_url import InvalidRepoUrl, parse_repo_url
from app.pipeline.config import load_pipeline_config
from app.pipeline.findings import FindingBuilderFactory, FindingBuildError
from app.pipeline.rules import load_non_production_filter, load_rule_catalog, template_environment
from app.ports.tools import PathNotAllowed, ToolInvocation, ToolName, ToolTimeout
from tests.support import BACKEND_DIR, RULES_DIR

SHA = "a" * 40
CATALOG = load_rule_catalog(RULES_DIR)
CONFIG = load_pipeline_config(BACKEND_DIR / "pipeline.yaml")


# --- determinism -------------------------------------------------------------------------------------------
def test_round_half_up_and_canonical_json() -> None:
    assert round_half_up(0.0000005) == 0.000001
    assert round_half_up(-0.0000005) == -0.000001
    assert round_half_up(2.675, 2) == 2.68
    assert round_half_up(-0.0) == 0.0
    with pytest.raises(ValueError):
        round_half_up(float("nan"))
    assert canonical_json({"b": 1, "a": [0.1234567, (1, 2)]}) == b'{"a":[0.123457,[1,2]],"b":1}'
    assert gzip_deterministic(b"x") == gzip_deterministic(b"x")


@given(st.floats(allow_nan=False, allow_infinity=False, min_value=-1e9, max_value=1e9))
def test_rounding_is_idempotent(value: float) -> None:
    once = round_half_up(value)
    assert round_half_up(once) == once


def test_seeds_and_sampling_are_deterministic() -> None:
    assert step_seed("analyze.cycles") == step_seed("analyze.cycles") != step_seed("analyze.coupling")
    items = [f"f{i}" for i in range(100)]
    assert hash_sample(items, 10) == hash_sample(reversed(items), 10)
    assert len(hash_sample(items, 10)) == 10
    with pytest.raises(ValueError):
        HeadClock(__import__("datetime").datetime(2024, 1, 1))


def test_ids_never_leak_emails() -> None:
    assert normalize_email("12345+Finn@users.noreply.github.com") == "finn"
    aid = author_id("Alice@Example.com")
    assert aid == author_id("alice@example.com") and "@" not in aid and aid.startswith("author:")
    assert edge_id("imports", "a", "b") != edge_id("imports", "b", "a")


# --- fingerprints and routes --------------------------------------------------------------------------------
def test_fingerprints_are_stable() -> None:
    a = fingerprint("ARCH-001", structural_anchor(["module:b", "module:a", "module:a"]))
    assert a == fingerprint("ARCH-001", "module:a,module:b") and len(a) == 16
    line = normalize_code_line("  foo(  x );   // comment")
    assert line == "foo( x );"
    assert code_anchor("sym:java:X", line, 0) != code_anchor("sym:java:X", line, 1)
    with pytest.raises(ValueError):
        structural_anchor([])


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("/api/courses/{courseId}/exercises", "/api/courses/{}/exercises"),
        ("api/users/:id?", "/api/users/{}"),
        ("/items/<int:item_id>/", "/items/{}"),
        ("/blog/[...slug]", "/blog/{}"),
        ("`/api/owners/${id}/visits`", "/api/owners/{}/visits"),
        ("${environment.apiUrl}/api/owners", f"{UNKNOWN_BASE}/api/owners"),
        ("https://host:8080//api//x?y=1#z", "/api/x"),
        ("/api/{id:[0-9]+}", "/api/{}"),
        ("", "/"),
    ],
)
def test_normalize_route(raw: str, expected: str) -> None:
    assert normalize_route(raw) == expected


# --- input validation ---------------------------------------------------------------------------------------
@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/a/b",
        "ssh://github.com/a/b",
        "git://github.com/a/b",
        "file:///etc",
        "https://user:pw@github.com/a/b",
        "https://github.com:443/a/b",
        "https://evil.com/a/b",
        "https://github.com/-a/b",
        "https://github.com/a",
        "https://github.com/a/b/c",
        "https://github.com/a/b?x=1",
    ],
)
def test_repo_url_rejections(url: str) -> None:
    with pytest.raises(InvalidRepoUrl):
        parse_repo_url(url, frozenset({"github.com", "gitlab.com"}))


def test_repo_url_accepts_and_normalizes() -> None:
    hosts = frozenset({"github.com", "gitlab.com"})
    parsed = parse_repo_url("https://github.com/ls1intum/Artemis.git/", hosts)
    assert (parsed.owner, parsed.repo, parsed.url) == (
        "ls1intum",
        "Artemis",
        "https://github.com/ls1intum/Artemis",
    )
    assert parse_repo_url("https://gitlab.com/group/sub/proj", hosts).owner == "group/sub"


# --- permalinks ---------------------------------------------------------------------------------------------
def test_link_providers() -> None:
    links = RepoLinkProvider(
        {
            "": RepoLocation("github.com", "o", "r"),
            "front": RepoLocation("gitlab.com", "g/s", "f"),
            "other": RepoLocation("git.example.com", "o", "r"),
        }
    )
    span = CodeSpan(path="src/a b.ts", start_line=3, end_line=5, commit_sha=SHA)
    assert links.file_url(span) == f"https://github.com/o/r/blob/{SHA}/src/a%20b.ts#L3-L5"
    single = CodeSpan(repo="front", path="front/x.ts", start_line=7, end_line=7, commit_sha=SHA)
    assert links.file_url(single) == f"https://gitlab.com/g/s/f/-/blob/{SHA}/x.ts#L7"
    assert (
        links.file_url(CodeSpan(repo="other", path="other/x", start_line=1, end_line=1, commit_sha=SHA))
        is None
    )
    assert links.compare_url("", "a", "b") == "https://github.com/o/r/compare/a...b"


# --- FindingBuilder -----------------------------------------------------------------------------------------
class _Step:
    id = "analyze.cycles"
    module_id = "be-11"


def test_finding_builder_uses_templates_severity_rules_and_weights() -> None:
    factory = FindingBuilderFactory(CATALOG, load_non_production_filter(RULES_DIR), "repo")
    fb = factory.for_step(_Step())
    span = CodeSpan(path="src/test/x/ATest.java", start_line=1, end_line=2, commit_sha=SHA)
    finding = fb.add(
        rule_id="ARCH-001", entities=("module:b", "module:a"), occurrences=(span,), template_vars={"n": 5}
    )
    title = template_environment().from_string(CATALOG.rules["ARCH-001"].title_template)
    assert finding.title == title.render(n=5).strip()
    assert finding.severity is Severity.CRITICAL  # severity rule n >= 4
    assert finding.production_weight == 0.5  # only test code
    assert finding.entity_ids == ("module:a", "module:b")
    with pytest.raises(FindingBuildError, match="duplicate"):
        fb.add(rule_id="ARCH-001", entities=("module:a", "module:b"), occurrences=(span,))
    with pytest.raises(FindingBuildError, match="may not emit"):
        fb.add(rule_id="DES-001", entities=("x",), occurrences=(span,))
    with pytest.raises(KeyError, match="CCR"):
        fb.add(rule_id="ARCH-999", entities=("x",), occurrences=(span,))
    assert fb.build() == (finding,)


# --- grading placeholder ------------------------------------------------------------------------------------
def test_grading_placeholder_caps_by_weakest_dimension() -> None:
    config = GradingConfig.model_validate(CONFIG.grading.model_dump())
    ratings = {f"rating:{d.value}": 5.0 for d in Dimension} | {"rating:security": 1.0}
    result = score(ScoringInput(metrics=ratings), config)
    assert result.overall.capped and result.overall.grade is Grade.D
    assert result.dimension(Dimension.SECURITY).grade is Grade.E
    empty = score(ScoringInput(metrics={}), config)
    assert empty.overall.confidence == 0.0 and all(d.rating is None for d in empty.dimensions)


# --- ToolRunner security ------------------------------------------------------------------------------------
def _python_registry() -> ToolRegistry:
    return ToolRegistry(
        {ToolName.LIZARD: ToolEntry(name=ToolName.LIZARD, path=Path(sys.executable), version="py")}
    )


def test_tool_runner_sanitizes_env_and_checks_paths(tmp_path: Path) -> None:
    runner = SubprocessToolRunner(
        _python_registry(),
        allowed_roots=(tmp_path,),
        scratch=tmp_path / "scratch",
        git_env={"GIT_TERMINAL_PROMPT": "0"},
    )
    out = runner.run(
        ToolInvocation(
            ToolName.LIZARD,
            ("-c", "import os,sys;sys.stdout.write(os.environ.get('SECRET_X','none')+'|'+os.environ['TZ'])"),
            cwd=tmp_path,
            timeout_s=30,
        )
    )
    assert out.exit_code == 0 and out.stdout == b"none|UTC"
    with pytest.raises(PathNotAllowed):
        runner.run(ToolInvocation(ToolName.LIZARD, ("-c", "pass"), cwd=Path(tmp_path).parent, timeout_s=5))
    outside = str(Path(tmp_path).parent / "elsewhere")
    with pytest.raises(PathNotAllowed):
        runner.run(ToolInvocation(ToolName.LIZARD, ("-c", "pass", outside), cwd=tmp_path, timeout_s=5))
    with pytest.raises(PathNotAllowed):
        runner.run(
            ToolInvocation(
                ToolName.LIZARD, ("-c", "pass"), cwd=tmp_path, timeout_s=5, extra_env={"PATH": "/x"}
            )
        )
    with pytest.raises(ToolTimeout):
        runner.run(
            ToolInvocation(ToolName.LIZARD, ("-c", "import time; time.sleep(30)"), cwd=tmp_path, timeout_s=1)
        )
    assert runner.version(ToolName.SCC) is None
    env = sanitized_environment(scratch=tmp_path / "s", git_env={}, proxies={}, tool_dirs=())
    assert env["PYTHONHASHSEED"] == "0" and env["npm_config_ignore_scripts"] == "true"


def test_tool_runner_caps_output(tmp_path: Path) -> None:
    from app.ports.tools import ToolOutputTooLarge

    runner = SubprocessToolRunner(
        _python_registry(), allowed_roots=(tmp_path,), scratch=tmp_path / "scratch", git_env={}
    )
    with pytest.raises(ToolOutputTooLarge):
        runner.run(
            ToolInvocation(
                ToolName.LIZARD,
                ("-c", "import sys; sys.stdout.write('x' * 500000)"),
                cwd=tmp_path,
                timeout_s=30,
                max_output_bytes=1000,
            )
        )
