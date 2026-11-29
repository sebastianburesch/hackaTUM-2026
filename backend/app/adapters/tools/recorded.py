"""``RecordedToolRunner`` (Abschnitt 8.2): replays outputs from
``tests/fixtures/tool_outputs/<tool>/<version>/<case>/`` (files ``stdout``, optional ``stderr``,
``exit_code``). Every tool adapter of a module is tested with it."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from app.ports.tools import ToolInvocation, ToolName, ToolNotAvailable, ToolOutput


@dataclass
class RecordedToolRunner:
    root: Path
    versions: Mapping[ToolName, str]
    cases: Mapping[ToolName, str]
    invocations: list[ToolInvocation] = field(default_factory=list)

    def version(self, tool: ToolName) -> str | None:
        return self.versions.get(tool)

    def run(self, inv: ToolInvocation) -> ToolOutput:
        version = self.versions.get(inv.tool)
        case = self.cases.get(inv.tool)
        if version is None or case is None:
            raise ToolNotAvailable(inv.tool)
        self.invocations.append(inv)
        directory = self.root / inv.tool.value / version / case
        if not directory.is_dir():
            raise FileNotFoundError(f"no recorded output at {directory}")

        def read(name: str) -> bytes:
            path = directory / name
            return path.read_bytes() if path.exists() else b""

        exit_code_text = read("exit_code").decode().strip()
        return ToolOutput(
            exit_code=int(exit_code_text) if exit_code_text else 0,
            stdout=read("stdout"),
            stderr=read("stderr"),
            duration_ms=0,
            tool_version=version,
        )
