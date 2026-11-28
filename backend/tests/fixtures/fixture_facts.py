"""Lightweight, regex-based fact extraction from the fixture repos – ONLY for building hand-made fixture
artifacts (Abschnitt 18.2). It is deliberately simple and knows the fixture code; the real extraction is the job
of the language modules (BE-03/BE-04), whose outputs later replace these fixtures (``make fixtures``)."""

import posixpath
import re
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from app.adapters.git.cli_git import CliGit
from app.adapters.git.hardening import install_hardening
from app.adapters.tools.registry import ToolRegistry
from app.adapters.tools.subprocess_runner import SubprocessToolRunner
from app.ports.git import CommitRecord, LogSpec
from app.ports.tools import ToolName

LANGUAGE_BY_EXT = {
    ".java": "java",
    ".ts": "typescript",
    ".js": "javascript",
    ".py": "python",
    ".go": "go",
    ".yml": "yaml",
    ".yaml": "yaml",
    ".xml": "xml",
    ".json": "json",
    ".md": "markdown",
    ".css": "css",
}
CONFIG_NAMES = ("pom.xml", "package.json", "tsconfig.json", "docker-compose.yml", "openapi.yml", ".gitignore")


@dataclass
class Method:
    name: str
    start: int
    end: int
    signature: str
    annotations: tuple[str, ...]
    is_public: bool
    is_constructor: bool
    params: tuple[str, ...]
    return_type: str | None
    fields_used: tuple[str, ...] = ()
    calls: tuple[str, ...] = ()


@dataclass
class TypeInfo:
    name: str
    kind: str
    start: int
    end: int
    annotations: tuple[str, ...]
    methods: list[Method] = field(default_factory=list)
    fields: list[tuple[str, int, str]] = field(default_factory=list)
    implements: tuple[str, ...] = ()


@dataclass
class ImportLine:
    specifier: str
    line: int
    raw: str
    type_only: bool = False


@dataclass
class HttpCallLine:
    method: str
    raw: str
    line: int


@dataclass
class FileFacts:
    path: str
    blob: str
    size: int
    text: str
    language: str | None
    package: str | None = None
    imports: list[ImportLine] = field(default_factory=list)
    types: list[TypeInfo] = field(default_factory=list)
    http_calls: list[HttpCallLine] = field(default_factory=list)
    endpoints: list[tuple[str, str, int, str]] = field(default_factory=list)
    """(method, route, line, handler)."""
    messages: list[tuple[str, str, int]] = field(default_factory=list)
    """(direction, topic, line)."""

    @property
    def lines(self) -> list[str]:
        return self.text.split("\n")

    @property
    def is_test(self) -> bool:
        return "/test/" in f"/{self.path}" or self.path.endswith(("Test.java", ".spec.ts"))

    @property
    def is_source(self) -> bool:
        return self.language in ("java", "typescript", "javascript", "python", "go")

    def line_of(self, needle: str, start: int = 1) -> int:
        for number, line in enumerate(self.lines, start=1):
            if number >= start and needle in line:
                return number
        raise ValueError(f"{needle!r} not found in {self.path}")

    def code_lines(self) -> tuple[int, int, int]:
        code = comment = blank = 0
        in_block = False
        for line in self.lines[:-1] if self.text.endswith("\n") else self.lines:
            stripped = line.strip()
            if not stripped:
                blank += 1
            elif in_block or stripped.startswith(("//", "/*", "*", "#")):
                comment += 1
                in_block = (in_block or stripped.startswith("/*")) and "*/" not in stripped
            else:
                code += 1
        return code, comment, blank


def _block_end(lines: list[str], start: int) -> int:
    depth = 0
    seen = False
    for index in range(start - 1, len(lines)):
        for char in lines[index]:
            if char == "{":
                depth += 1
                seen = True
            elif char == "}":
                depth -= 1
        if seen and depth <= 0:
            return index + 1
    return start


_JAVA_TYPE = re.compile(r"^(public\s+)?(abstract\s+)?(class|interface|record|enum)\s+(\w+)(.*)$")
_JAVA_METHOD = re.compile(
    r"^\s+(public|private|protected)?\s*(static\s+)?([\w<>\[\], .]+?\s+)?(\w+)\(([^)]*)\)?\s*(throws [\w, .]+)?\s*\{?\s*$"
)
_JAVA_FIELD = re.compile(r"^\s+(private|protected|public)\s+(final\s+)?([\w<>, .]+)\s+(\w+)(\s*=.*)?;\s*$")
_MAPPING = re.compile(r'@(Get|Post|Put|Delete|Patch|Request)Mapping(\("([^"]*)"\))?')


def parse_java(facts: FileFacts) -> None:
    lines = facts.lines
    pending: list[str] = []
    class_route = ""
    current: TypeInfo | None = None
    for number, line in enumerate(lines, start=1):
        stripped = line.strip()
        if stripped.startswith("package "):
            facts.package = stripped[len("package ") : -1]
        elif stripped.startswith("import "):
            spec = stripped[len("import ") : -1].removeprefix("static ").strip()
            facts.imports.append(ImportLine(spec, number, stripped))
        elif stripped.startswith("@"):
            name = stripped[1:].split("(")[0]
            pending.append(name)
            mapping = _MAPPING.match(stripped)
            if mapping and current is None and name == "RequestMapping":
                class_route = mapping.group(3) or ""
            continue
        match = _JAVA_TYPE.match(stripped)
        if match and current is None:
            current = TypeInfo(
                match.group(4), match.group(3), number, _block_end(lines, number), tuple(pending)
            )
            rest = match.group(5)
            if "implements" in rest:
                current.implements = tuple(
                    s.strip() for s in rest.split("implements", 1)[1].strip(" {").split(",")
                )
            facts.types.append(current)
        elif current is not None:
            field_match = _JAVA_FIELD.match(line)
            method_match = _JAVA_METHOD.match(line)
            if field_match and "(" not in field_match.group(3):
                current.fields.append((field_match.group(4), number, field_match.group(3).strip()))
            elif method_match and method_match.group(4) not in (
                "if",
                "for",
                "while",
                "switch",
                "return",
                "catch",
                "new",
            ):
                name = method_match.group(4)
                end = _block_end(lines, number) if line.rstrip().endswith("{") else number
                params = tuple(
                    p.strip().split(" ")[-2]
                    for p in (method_match.group(5) or "").split(",")
                    if len(p.strip().split(" ")) >= 2
                )
                body = "\n".join(lines[number:end])
                method = Method(
                    name=name,
                    start=number,
                    end=end,
                    signature=line.strip().rstrip("{").strip(),
                    annotations=tuple(pending),
                    is_public=(method_match.group(1) or "") == "public",
                    is_constructor=name == current.name,
                    params=params,
                    return_type=(method_match.group(3) or "").strip() or None,
                    fields_used=tuple(
                        sorted({f for f, _l, _t in current.fields if re.search(rf"\b{f}\b", body)})
                    ),
                    calls=tuple(sorted(set(re.findall(r"\b(\w+)\(", body)))),
                )
                current.methods.append(method)
                for back in range(number - 1, max(0, number - 4), -1):
                    mapping = _MAPPING.match(lines[back - 1].strip())
                    if mapping:
                        verb = mapping.group(1).upper()
                        route = class_route + (mapping.group(3) or "")
                        facts.endpoints.append(("ANY" if verb == "REQUEST" else verb, route, back, name))
                        break
        pending = []
        for match_send in re.finditer(r'kafka\.send\("([^"]+)"', line):
            facts.messages.append(("produce", match_send.group(1), number))
        listener = re.search(r'@KafkaListener\(topics = "([^"]+)"\)', line)
        if listener:
            facts.messages.append(("consume", listener.group(1), number))


_TS_IMPORT = re.compile(r"^import\s+(type\s+)?(.+?)\s+from\s+'([^']+)';|^import\s+'([^']+)';")
_TS_CLASS = re.compile(r"^export\s+(class|interface)\s+(\w+)")
_TS_METHOD = re.compile(r"^  (\w+)\(([^)]*)\)\s*\{\s*$")
_TS_HTTP = re.compile(r"this\.http\.(get|post|put|delete|patch)(<[^>]*>)?\((['`])([^'`]*)\3")


def parse_ts(facts: FileFacts) -> None:
    lines = facts.lines
    pending: list[str] = []
    current: TypeInfo | None = None
    for number, line in enumerate(lines, start=1):
        stripped = line.strip()
        match = _TS_IMPORT.match(stripped)
        if match:
            spec = match.group(3) or match.group(4)
            facts.imports.append(ImportLine(spec, number, stripped, type_only=bool(match.group(1))))
            continue
        if stripped.startswith("@"):
            pending.append(stripped[1:].split("(")[0])
            continue
        cls = _TS_CLASS.match(stripped)
        if cls:
            current = TypeInfo(cls.group(2), cls.group(1), number, _block_end(lines, number), tuple(pending))
            facts.types.append(current)
            pending = []
            continue
        method = _TS_METHOD.match(line)
        if method and current is not None:
            end = _block_end(lines, number)
            current.methods.append(
                Method(
                    method.group(1),
                    number,
                    end,
                    stripped.rstrip("{").strip(),
                    (),
                    True,
                    method.group(1) == "constructor",
                    (),
                    None,
                )
            )
        for http in _TS_HTTP.finditer(line):
            facts.http_calls.append(HttpCallLine(http.group(1).upper(), http.group(4), number))


@dataclass
class RepoFacts:
    name: str
    git_dir: Path
    head: str
    files: dict[str, FileFacts]
    commits: list[CommitRecord]
    first_commit: CommitRecord
    head_date: datetime


def tool_runner(roots: tuple[Path, ...], scratch: Path) -> SubprocessToolRunner:
    hardening = install_hardening(scratch / "hardening")
    return SubprocessToolRunner(
        ToolRegistry.detect((ToolName.GIT,)),
        allowed_roots=roots,
        scratch=scratch / "tools",
        git_env=hardening.env(),
    )


def load_repo(name: str, git_dir: Path, scratch: Path) -> RepoFacts:
    git = CliGit(tool_runner((git_dir.parent, scratch), scratch), git_dir)
    head = git.resolve("HEAD")
    files: dict[str, FileFacts] = {}
    for entry in git.ls_tree(head):
        if entry.is_symlink or entry.is_submodule:
            continue
        data = git.read_blob(entry.blob, 10 * 1024 * 1024)
        ext = posixpath.splitext(entry.path)[1]
        facts = FileFacts(
            entry.path,
            entry.blob,
            entry.size,
            data.decode("utf-8", errors="replace"),
            LANGUAGE_BY_EXT.get(ext),
        )
        if facts.language == "java":
            parse_java(facts)
        elif facts.language == "typescript":
            parse_ts(facts)
        files[entry.path] = facts
    commits = list(git.log(head, LogSpec(no_merges=True)))
    first = commits[-1]
    return RepoFacts(
        name, git_dir, head, dict(sorted(files.items())), commits, first, commits[0].meta.committer_date
    )
