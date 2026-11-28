"""ToolRunner port – the ONLY place that starts processes (Abschnitt 8.2)."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum
from pathlib import Path
from typing import Protocol


class ToolName(StrEnum):
    GIT = "git"
    SCC = "scc"
    LIZARD = "lizard"
    JSCPD = "jscpd"
    RUFF = "ruff"
    PMD = "pmd"
    CHECKSTYLE = "checkstyle"
    BIOME = "biome"
    SHELLCHECK = "shellcheck"
    HADOLINT = "hadolint"
    EDITORCONFIG_CHECKER = "editorconfig-checker"
    GITLEAKS = "gitleaks"
    OSV_SCANNER = "osv-scanner"
    TRIVY = "trivy"
    SYFT = "syft"
    OPENGREP = "opengrep"
    GOVULNCHECK = "govulncheck"
    DEPCRUISE = "depcruise"
    DOT = "dot"
    AST_GREP = "ast-grep"


@dataclass(frozen=True)
class ToolInvocation:
    tool: ToolName
    args: tuple[str, ...]
    cwd: Path
    timeout_s: int
    extra_env: Mapping[str, str] = field(default_factory=dict)
    max_output_bytes: int = 256 * 1024 * 1024
    stdin_bytes: bytes | None = None
    """E.g. a file list for lizard/ast-grep – never shell text."""


@dataclass(frozen=True)
class ToolOutput:
    exit_code: int
    stdout: bytes
    stderr: bytes
    duration_ms: int
    tool_version: str


class ToolError(Exception):
    pass


class ToolNotAvailable(ToolError):
    def __init__(self, tool: ToolName) -> None:
        super().__init__(f"tool {tool.value!r} is not installed (TOOL_REGISTRY)")
        self.tool = tool


class ToolTimeout(ToolError):
    def __init__(self, tool: ToolName, timeout_s: int) -> None:
        super().__init__(f"tool {tool.value!r} exceeded its timeout of {timeout_s}s (process group killed)")
        self.tool = tool


class ToolOutputTooLarge(ToolError):
    def __init__(self, tool: ToolName, limit: int) -> None:
        super().__init__(f"tool {tool.value!r} produced more than {limit} bytes of output")
        self.tool = tool


class PathNotAllowed(ToolError):
    """A cwd or path argument outside the job workspace, the mirror or the rules directory."""


class ToolFailed(ToolError):
    def __init__(self, tool: ToolName, exit_code: int, stderr_tail: bytes) -> None:
        tail = stderr_tail.decode("utf-8", errors="replace")
        super().__init__(f"tool {tool.value!r} failed with exit code {exit_code}: {tail}")
        self.tool = tool
        self.exit_code = exit_code


class ToolRunner(Protocol):
    def run(self, inv: ToolInvocation) -> ToolOutput: ...

    def version(self, tool: ToolName) -> str | None:
        """``None`` = not installed → the step becomes ``not_applicable``."""
        ...
