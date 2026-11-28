import hashlib
from pathlib import Path

import pytest

from app.adapters.tools.recorded import RecordedToolRunner
from app.contracts.plugins import RepoIndex
from app.domain.models.common import Tier
from app.domain.models.inventory import FileClass, FileInventory, InventoryFile
from app.domain.models.parse import FunctionComplexityTable, LocTable, UniversalIndex
from app.pipeline.language import LanguageRegistry
from app.ports.tools import ToolName
from app.steps.parse_core import LANGUAGE_PLUGINS
from app.steps.parse_core.steps import Complexity, Loc, Universal
from tests.fixtures.repos.skeletons import POLYGLOT_BROAD, STYLE_MIXED
from tests.support import make_context


@pytest.fixture
def style_inventory(tmp_path):
    checkout = tmp_path / "checkout"
    files = []
    for path, source in sorted(STYLE_MIXED.commits[0].changes.items()):
        assert isinstance(source, str)
        target = checkout / path
        target.parent.mkdir(parents=True, exist_ok=True)
        data = source.encode()
        target.write_bytes(data)
        files.append(
            InventoryFile(
                path=path,
                blob=hashlib.sha1(data).hexdigest(),
                size=len(data),
                language="typescript",
                file_class=FileClass.SOURCE,
            )
        )
    return checkout, {"inventory.files": FileInventory(files=tuple(files))}


@pytest.fixture
def tools():
    return RecordedToolRunner(
        Path(__file__).with_name("recordings"),
        {ToolName.SCC: "3.5.0", ToolName.LIZARD: "1.19.0"},
        {ToolName.SCC: "style-mixed", ToolName.LIZARD: "style-mixed"},
    )


def test_loc_counts_fixture_source(style_inventory, tmp_path, tools):
    checkout, inputs = style_inventory
    step = Loc()
    ctx = make_context(step, workdir=checkout, extra_inputs=inputs, tmp=tmp_path, tools=tools)
    result = step.run(ctx, step.Params())
    artifact = result.artifacts["metrics.loc"]
    assert isinstance(artifact, LocTable)
    assert artifact.code_lines()["src/a.ts"] == 3
    assert result.coverage is None
    assert artifact.tool_version == "3.5.0"


def test_fixture_function_complexity(style_inventory, tmp_path, tools):
    checkout, inputs = style_inventory
    step = Complexity()
    ctx = make_context(step, workdir=checkout, extra_inputs=inputs, tmp=tmp_path, tools=tools)
    artifact = step.run(ctx, step.Params()).artifacts["complexity.functions"]
    assert isinstance(artifact, FunctionComplexityTable)
    function = next(function for function in artifact.functions if function.path == "src/b.ts")
    assert function.name == "BadName"
    assert function.ccn == 1
    assert function.span.end_line == 4
    assert artifact.tool_version == "1.19.0"
    assert step.run(ctx, step.Params()).artifacts["complexity.functions"] == artifact
    assert len(tools.invocations) == 1


def test_universal_style_and_signatures(style_inventory, tmp_path):
    checkout, inputs = style_inventory
    complexity = Complexity()
    ctx = make_context(complexity, workdir=checkout, extra_inputs=inputs, tmp=tmp_path)
    measurements = complexity.run(ctx, complexity.Params()).artifacts
    step = Universal()
    ctx = make_context(step, workdir=checkout, extra_inputs=inputs | measurements, tmp=tmp_path)
    artifact = step.run(ctx, step.Params()).artifacts["universal.files"]
    assert isinstance(artifact, UniversalIndex)
    by_path = {file.path: file for file in artifact.files}
    assert by_path["src/a.ts"].style.indent_width == 2
    assert by_path["src/b.ts"].style.indent == "tabs"
    assert by_path["src/c.ts"].style.line_endings == "crlf"
    assert len(by_path["src/a.ts"].functions[0].minhash) == 64
    assert step.run(ctx, step.Params()).artifacts["universal.files"] == artifact


def test_polyglot_broad_tiers_and_internal_imports():
    registry = LanguageRegistry(LANGUAGE_PLUGINS)
    sources = POLYGLOT_BROAD.commits[0].changes
    parsed = {}
    for path, source in sources.items():
        plugin = registry.best_for(path)
        if path.endswith(".cob"):
            assert registry.tier_for(path) is Tier.UNIVERSAL
        else:
            assert plugin is not None
            assert isinstance(source, str)
            parsed[path] = plugin.parse(path, source.encode())
            assert parsed[path].tier is Tier.BROAD
    index = RepoIndex(
        commit_sha="1" * 40,
        paths=sources,
        config_texts={},
        syntax=parsed,
        languages={path: file.language for path, file in parsed.items()},
    )
    for origin, target in (
        ("rust/src/main.rs", "rust/src/util.rs"),
        ("csharp/App/Program.cs", "csharp/App/Services/Greeter.cs"),
        ("ruby/app.rb", "ruby/lib.rb"),
    ):
        plugin = registry.best_for(origin)
        assert plugin is not None
        assert {edge.target for edge in plugin.resolver(index).resolve(parsed[origin])} == {target}
