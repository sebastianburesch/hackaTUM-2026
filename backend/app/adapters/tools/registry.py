"""TOOL_REGISTRY (Abschnitt 19.2): absolute binary path and pinned version per tool. Created at image build
time (``/opt/tools/registry.json``) and validated at worker start (each tool once with ``--version``)."""

import json
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from app.ports.tools import ToolName


@dataclass(frozen=True)
class ToolEntry:
    name: ToolName
    path: Path
    version: str
    version_args: tuple[str, ...] = ("--version",)
    prefix_args: tuple[str, ...] = ()
    """E.g. ``("-jar", "/opt/tools/pmd.jar")`` for Java-based tools."""


class ToolRegistryError(RuntimeError):
    pass


class ToolRegistry:
    def __init__(self, entries: dict[ToolName, ToolEntry]) -> None:
        self._entries = dict(entries)

    @classmethod
    def from_file(cls, path: Path) -> "ToolRegistry":
        raw = json.loads(path.read_text(encoding="utf-8"))
        entries: dict[ToolName, ToolEntry] = {}
        for name, item in sorted(raw.get("tools", {}).items()):
            tool = ToolName(name)
            entries[tool] = ToolEntry(
                name=tool,
                path=Path(item["path"]),
                version=str(item["version"]),
                version_args=tuple(item.get("version_args", ["--version"])),
                prefix_args=tuple(item.get("prefix_args", [])),
            )
        return cls(entries)

    @classmethod
    def detect(cls, tools: tuple[ToolName, ...] = (ToolName.GIT,)) -> "ToolRegistry":
        """Development fallback (no image): locate tools on PATH and read their version once."""
        entries: dict[ToolName, ToolEntry] = {}
        for tool in tools:
            found = shutil.which(tool.value)
            if not found:
                continue
            completed = subprocess.run([found, "--version"], capture_output=True, timeout=30, check=False)
            version = completed.stdout.decode("utf-8", errors="replace").strip().splitlines()[:1]
            entries[tool] = ToolEntry(
                name=tool, path=Path(found), version=version[0] if version else "unknown"
            )
        return cls(entries)

    def get(self, tool: ToolName) -> ToolEntry | None:
        return self._entries.get(tool)

    def tools(self) -> tuple[ToolName, ...]:
        return tuple(sorted(self._entries))

    def validate(self) -> None:
        """Run ``--version`` for every registered tool; fail fast if a binary is missing or broken."""
        problems = []
        for tool, entry in sorted(self._entries.items()):
            if not entry.path.exists():
                problems.append(f"{tool.value}: {entry.path} does not exist")
                continue
            completed = subprocess.run(
                [str(entry.path), *entry.prefix_args, *entry.version_args],
                capture_output=True,
                timeout=60,
                check=False,
            )
            if completed.returncode != 0:
                problems.append(f"{tool.value}: version check exited with {completed.returncode}")
        if problems:
            raise ToolRegistryError("; ".join(problems))
