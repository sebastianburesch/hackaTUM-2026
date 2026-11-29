"""Read manifest declarations and summarize the classified source inventory."""

import json
import re
import tomllib
from collections import Counter
from pathlib import Path, PurePosixPath
from typing import Any

from app.contracts.stages import Scope
from app.domain.models.inventory import (
    ANALYZED_CLASSES,
    DeclaredStandard,
    FileClass,
    FileInventory,
    LanguageShare,
    RepoProfile,
    RepoType,
    Subsystem,
)
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import StepParams, StepResult
from app.ports.tools import ToolError, ToolInvocation, ToolName
from app.steps.repository.history import RepositoryStep, git_for

BUILD = {
    "package.json": "npm",
    "pyproject.toml": "python",
    "setup.cfg": "python",
    "requirements.txt": "python",
    "cargo.toml": "cargo",
    "go.mod": "go",
    "go.work": "go",
    "pom.xml": "maven",
    "build.gradle": "gradle",
    "build.gradle.kts": "gradle",
    "gemfile": "bundler",
    "composer.json": "composer",
    "makefile": "make",
    "cmakelists.txt": "cmake",
    "chart.yaml": "helm",
    "kustomization.yaml": "kubernetes",
}
LOCKFILES = {
    "package-lock.json",
    "npm-shrinkwrap.json",
    "yarn.lock",
    "pnpm-lock.yaml",
    "poetry.lock",
    "uv.lock",
    "pipfile.lock",
    "go.sum",
    "cargo.lock",
    "gemfile.lock",
    "composer.lock",
}
STANDARDS = {
    ".editorconfig": "editorconfig",
    ".eslintrc": "eslint",
    "eslint.config": "eslint",
    ".prettierrc": "prettier",
    "prettier.config": "prettier",
    "biome.json": "biome",
    "ruff.toml": "ruff",
    ".ruff.toml": "ruff",
    ".flake8": "flake8",
    ".pylintrc": "pylint",
    "pylintrc": "pylint",
    ".golangci": "golangci",
    "checkstyle": "checkstyle",
    "pmd": "pmd",
}
FRAMEWORKS = {
    "spring": ("org.springframework", "spring-boot"),
    "angular": ("@angular/core",),
    "react": ('"react"',),
    "vue": ('"vue"',),
    "fastapi": ("fastapi",),
    "django": ("django",),
    "express": ('"express"',),
}
TEST_FRAMEWORKS = {
    "junit": "junit",
    "pytest": "pytest",
    "jest": '"jest"',
    "vitest": '"vitest"',
    "mocha": '"mocha"',
    "playwright": "@playwright/test",
    "testng": "testng",
}


@register_step
class Profile(RepositoryStep):
    id = "repository.profile"
    version = "1.0.1"
    tools = (ToolName.SCC,)
    scope = Scope.SNAPSHOT
    requires = ("inventory.files",)
    provides = ("repo.profile",)

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        inventory = ctx.inputs.get("inventory.files", FileInventory)
        git = git_for(ctx)
        build_systems: set[str] = set()
        manifests: list[str] = []
        ci_files: list[str] = []
        standards: set[tuple[str, str, bool]] = set()
        frameworks: set[str] = set()
        test_frameworks: set[str] = set()
        language_files: Counter[str] = Counter()
        code_lines: Counter[str] = Counter()
        subsystem_roots: dict[str, Counter[str]] = {}
        types: set[RepoType] = set()
        has_lock = False
        workspaces = False
        source_dir = ctx.scratch / "profile-sources"
        source_files: dict[str, tuple[str, int]] = {}
        if ctx.tools.version(ToolName.SCC):
            source_dir.mkdir(exist_ok=True)

        for entry in inventory.files:
            path = entry.path
            name = PurePosixPath(path).name.casefold()
            has_lock |= name in LOCKFILES
            if (
                path.startswith(".github/workflows/")
                or name in {".gitlab-ci.yml", "jenkinsfile", "azure-pipelines.yml", ".travis.yml"}
                or path == ".circleci/config.yml"
            ):
                ci_files.append(path)
            if entry.file_class not in {FileClass.VENDORED, FileClass.GENERATED, FileClass.ASSET}:
                for prefix, tool in STANDARDS.items():
                    if name == prefix or name.startswith(prefix + "."):
                        standards.add((tool, path, not name.endswith((".js", ".cjs", ".mjs", ".ts"))))
            system = BUILD.get(name)
            if name.startswith("dockerfile") or name in {"compose.yaml", "docker-compose.yml"}:
                system = "docker"
            if entry.file_class == FileClass.CONFIG and (system or name == "requirements.txt"):
                assert system is not None
                build_systems.add(system)
                manifests.append(path)
                if system in {"docker", "kubernetes", "helm"}:
                    types.add("infra")
                if entry.too_large:
                    continue
                data = git.read_blob(entry.blob, max(entry.size, 1)).decode(errors="replace")
                lower = data.lower()
                frameworks.update(k for k, markers in FRAMEWORKS.items() if any(m in lower for m in markers))
                test_frameworks.update(k for k, marker in TEST_FRAMEWORKS.items() if marker in lower)
                if name == "package.json":
                    package = package_manifest(data)
                    workspaces |= bool(package.get("workspaces"))
                    if package.get("bin") or package.get("private"):
                        types.add("app")
                    elif package.get("main") or package.get("exports"):
                        types.add("library")
                if name == "pyproject.toml":
                    try:
                        project = tomllib.loads(data)
                    except tomllib.TOMLDecodeError:
                        project = {}
                    project_metadata = project.get("project")
                    if isinstance(project_metadata, dict) and project_metadata.get("scripts"):
                        types.add("app")
                    elif "build-system" in project:
                        types.add("library")
                    tools = project.get("tool")
                    if isinstance(tools, dict):
                        standards.update((tool, path, True) for tool in ("ruff", "pylint") if tool in tools)
                if name == "cargo.toml":
                    workspaces |= bool(re.search(r"^\[workspace\]", data, re.MULTILINE))

            if entry.file_class not in ANALYZED_CLASSES or entry.language is None:
                continue
            language_files[entry.language] += 1
            if not entry.too_large:
                blob = git.read_blob(entry.blob, max(entry.size, 1))
                source = blob.decode(errors="replace")
                lines = source_line_count(source)
                code_lines[entry.language] += lines
                suffix = PurePosixPath(path).suffix.lower()
                if source_dir.is_dir() and suffix.removeprefix(".").isalnum() and len(suffix) <= 20:
                    name_for_tool = f"{len(source_files)}{suffix}"
                    (source_dir / name_for_tool).write_bytes(blob)
                    source_files[name_for_tool] = (entry.language, lines)
                if entry.language.casefold() == "go" and re.search(
                    r"^package\s+main\b", source, re.MULTILINE
                ):
                    types.add("app")
                if name in {"main.rs", "main.py", "__main__.py"}:
                    types.add("app")
            if entry.file_class == FileClass.SOURCE:
                root = source_root(path)
                if root:
                    subsystem_roots.setdefault(root, Counter())[entry.language] += 1

        for language, difference in scc_corrections(ctx, source_files):
            code_lines[language] += difference
        code_total = sum(code_lines.values())
        file_total = sum(language_files.values())
        languages = tuple(
            LanguageShare(
                language=lang,
                files=language_files[lang],
                code_lines=code_lines[lang],
                share=code_lines[lang] / code_total if code_total else language_files[lang] / file_total,
            )
            for lang in sorted(language_files, key=lambda key: (-code_lines[key], -language_files[key], key))
        )
        subsystems = tuple(
            Subsystem(name=root, root=root, language=min(counts, key=lambda lang: (-counts[lang], lang)))
            for root, counts in sorted(subsystem_roots.items())
        )
        repo_type: RepoType = "mixed"
        if workspaces or len({root.split("/src", 1)[0] for root in subsystem_roots}) > 1:
            repo_type = "monorepo"
        elif types == {"infra"} and not languages:
            repo_type = "infra"
        elif "app" in types:
            repo_type = "app"
        elif "library" in types:
            repo_type = "library"

        return StepResult(
            artifacts={
                "repo.profile": RepoProfile(
                    repo_type=repo_type,
                    languages=languages,
                    build_systems=tuple(sorted(build_systems)),
                    ci_files=tuple(ci_files),
                    declared_standards=tuple(
                        DeclaredStandard(tool=tool, path=path, readable_without_execution=readable)
                        for tool, path, readable in sorted(standards)
                    ),
                    test_frameworks=tuple(sorted(test_frameworks)),
                    subsystems=subsystems,
                    manifests=tuple(manifests),
                    has_lockfiles=has_lock,
                    frameworks=tuple(sorted(frameworks)),
                )
            }
        )


def scc_corrections(ctx: StepContext, names: dict[str, tuple[str, int]]) -> tuple[tuple[str, int], ...]:
    if not names:
        return ()
    try:
        result = ctx.tools.run(
            ToolInvocation(
                tool=ToolName.SCC,
                args=("--by-file", "--format", "json", "profile-sources"),
                cwd=ctx.scratch,
                timeout_s=120,
            )
        )
        if result.exit_code:
            return ()
        return tuple(
            (names[name][0], int(row["Code"]) - names[name][1])
            for language in json.loads(result.stdout)
            for row in language["Files"] or ()
            if (name := Path(row["Location"]).name) in names
        )
    except (ToolError, ValueError, TypeError, KeyError):
        return ()


def source_line_count(source: str) -> int:
    return sum(
        bool(line.strip()) and not line.lstrip().startswith(("#", "//", "/*", "*", "*/", "<!--"))
        for line in source.splitlines()
    )


def package_manifest(source: str) -> dict[str, Any]:
    try:
        model = json.loads(source)
    except (ValueError, RecursionError):
        return {}
    return model if isinstance(model, dict) else {}


def source_root(path: str) -> str | None:
    pieces = path.split("/")[:-1]
    if "src" not in pieces:
        return None
    idx = pieces.index("src")
    end = idx + 1
    if pieces[end : end + 1] == ["main"] and len(pieces) >= end + 2:
        end += 2
    return "/".join(pieces[:end])
