"""``analyze.security.secrets``: gitleaks over the whole history reachable from HEAD (git mode, ``--redact``) plus
committed key files (``*.p12``, ``*.pfx``, ``*.jks``, ``*.keystore``, ``*.pem``/``*.key`` with a private key)
[MVP: Artemis keystore finding].

Secrets are never verified, never stored and never displayed: the report's ``Secret``/``Match`` fields are not read
at all (and are redacted by gitleaks anyway); only rule, file, line and commit survive. Author and e-mail fields of
the report are ignored as well. The repository's ``.gitleaks.toml`` and ``.gitleaksignore`` at HEAD are honoured
(a config that extends another file by path is ignored, because that path would point outside the repository)."""

import json
import tomllib
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any

from app.contracts.stages import Scope, Stage
from app.domain.fingerprint import secret_anchor
from app.domain.ids import file_id, repo_id
from app.domain.models.common import CodeSpan, LineSpan
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import StepParams, StepResult, ToolUnavailableError
from app.ports.git import LogSpec
from app.ports.tools import ToolFailed, ToolInvocation, ToolName
from app.steps.security._common import SecurityStep

KEYSTORE_SUFFIXES = frozenset({".p12", ".pfx", ".jks", ".keystore", ".bks"})
PEM_SUFFIXES = frozenset({".pem", ".key", ".ppk"})
GENERIC_RULES = frozenset({"generic-api-key"})
CONFIDENCE_SPECIFIC = 0.9
CONFIDENCE_GENERIC = 0.5
"""heuristic:be-18 – generic entropy-based rules produce more false positives (Steckbrief)."""
KEY_FILE_RULE = "key-file"


class SecretsParams(StepParams):
    timeout_s: int = 1200
    max_target_megabytes: int = 2


@dataclass
class Leak:
    rule: str
    path: str
    description: str
    commits: set[str]
    first: tuple[str, str, int]
    """(date, commit, line) of the earliest occurrence."""


@register_step
class SecuritySecrets(SecurityStep):
    id = "analyze.security.secrets"
    stage = Stage.ANALYZE
    scope = Scope.HISTORY
    provides = ("metrics/analyze.security.secrets", "findings/analyze.security.secrets")
    optional = True
    tools = (ToolName.GITLEAKS,)
    Params = SecretsParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, SecretsParams)
        if ctx.tools.version(ToolName.GITLEAKS) is None:
            raise ToolUnavailableError(ToolName.GITLEAKS)
        if ctx.mirror is None or ctx.git is None:
            return StepResult(coverage=self.note("no git mirror available", status="not_applicable"))
        head = ctx.analysis.head_sha
        notes: list[str] = []
        args = ["git", "--redact", "--no-banner", "--log-level", "error", "--report-format", "json"]
        args += [
            "--report-path",
            "-",
            "--exit-code",
            "0",
            "--max-target-megabytes",
            str(params.max_target_megabytes),
        ]
        config = ctx.git.show(head, ".gitleaks.toml")
        if config is not None:
            if self._safe_config(config):
                (ctx.scratch / "gitleaks.toml").write_bytes(config)
                args += ["--config", "gitleaks.toml"]
            else:
                notes.append(
                    ".gitleaks.toml des Repos ignoriert (ungültig oder erweitert eine Datei per Pfad)"
                )
        ignore_dir = ctx.scratch / "gitleaks-ignore"
        ignore_dir.mkdir(exist_ok=True)
        ignore = ctx.git.show(head, ".gitleaksignore")
        if ignore is not None:
            (ignore_dir / ".gitleaksignore").write_bytes(ignore)
        args += ["--gitleaks-ignore-path", "gitleaks-ignore", "--log-opts", head, str(ctx.mirror)]
        output = ctx.tools.run(
            ToolInvocation(
                tool=ToolName.GITLEAKS, args=tuple(args), cwd=ctx.scratch, timeout_s=params.timeout_s
            )
        )
        if output.exit_code != 0:
            raise ToolFailed(ToolName.GITLEAKS, output.exit_code, output.stderr[-4000:])
        report = json.loads(output.stdout or b"[]")
        leaks = self._leaks(report if isinstance(report, list) else [])
        leaks.extend(self._key_files(ctx, head, {leak.path for leak in leaks}))
        return self._result(ctx, head, leaks, notes)

    @staticmethod
    def _safe_config(content: bytes) -> bool:
        try:
            parsed = tomllib.loads(content.decode("utf-8"))
        except (UnicodeDecodeError, tomllib.TOMLDecodeError):
            return False
        extend = parsed.get("extend", {})
        return not (isinstance(extend, dict) and "path" in extend)

    @staticmethod
    def _leaks(report: list[Any]) -> list[Leak]:
        groups: dict[tuple[str, str], Leak] = {}
        for item in report:
            if not isinstance(item, dict):
                continue
            rule, path, commit = (
                str(item.get("RuleID", "")),
                str(item.get("File", "")),
                str(item.get("Commit", "")),
            )
            if not rule or not path or len(commit) != 40:
                continue
            line = int(item.get("StartLine") or 0)
            occurrence = (str(item.get("Date", "")), commit, max(line, 1))
            leak = groups.get((rule, path))
            if leak is None:
                groups[(rule, path)] = Leak(
                    rule, path, str(item.get("Description", "")), {commit}, occurrence
                )
            else:
                leak.commits.add(commit)
                leak.first = min(leak.first, occurrence)
        return [groups[key] for key in sorted(groups)]

    @staticmethod
    def _key_files(ctx: StepContext, head: str, known: set[str]) -> list[Leak]:
        assert ctx.git is not None
        found: dict[str, Leak] = {}
        for record in ctx.git.log(head, LogSpec(no_merges=False, renames=False)):
            for entry in record.files:
                suffix = PurePosixPath(entry.path).suffix.lower()
                if entry.path in known or suffix not in KEYSTORE_SUFFIXES | PEM_SUFFIXES:
                    continue
                if suffix in PEM_SUFFIXES:
                    content = ctx.git.show(record.meta.sha, entry.path) or b""
                    if b"PRIVATE KEY" not in content[:65536]:
                        continue
                occurrence = (record.meta.committer_date.isoformat(), record.meta.sha, 1)
                leak = found.get(entry.path)
                if leak is None:
                    found[entry.path] = Leak(
                        KEY_FILE_RULE, entry.path, "Committed key file", {record.meta.sha}, occurrence
                    )
                else:
                    leak.commits.add(record.meta.sha)
                    leak.first = min(leak.first, occurrence)
        return [found[path] for path in sorted(found)]

    @staticmethod
    def _still_present(ctx: StepContext, head: str, commit: str, leak: Leak, line: int) -> bool:
        """Is the leaked line (key file: the file content) unchanged at HEAD? Compared in memory only, the line is
        never stored, logged or returned."""
        assert ctx.git is not None
        current = ctx.git.show(head, leak.path)
        if current is None:
            return False
        original = ctx.git.show(commit, leak.path) or b""
        if leak.rule == KEY_FILE_RULE or line < 1:
            return current == original
        lines = original.splitlines()
        if line > len(lines) or not lines[line - 1].strip():
            return True  # cannot locate the line: assume it is still there (conservative)
        return lines[line - 1].strip() in {item.strip() for item in current.splitlines()}

    def _result(self, ctx: StepContext, head: str, leaks: list[Leak], notes: list[str]) -> StepResult:
        assert ctx.git is not None
        builder = ctx.findings.for_step(self)
        in_head_count = 0
        for leak in sorted(leaks, key=lambda item: (item.rule, item.path)):
            _, commit, line = leak.first
            try:
                span = CodeSpan.at(leak.path, LineSpan(start_line=line, end_line=line), commit)
            except ValueError:
                continue
            in_head = self._still_present(ctx, head, commit, leak, line)
            in_head_count += in_head
            ident = file_id(leak.path)
            builder.add(
                rule_id="SEC-003",
                entities=(ident,),
                anchor=secret_anchor(leak.rule, commit, leak.path),
                primary_span=span,
                confidence=CONFIDENCE_GENERIC if leak.rule in GENERIC_RULES else CONFIDENCE_SPECIFIC,
                facts=(
                    self.fact(
                        "secret_commits",
                        ident,
                        len(leak.commits),
                        f"{leak.rule}: in {len(leak.commits)} Commit(s), zuerst {commit[:12]}",
                    ),
                ),
                template_vars={
                    "kind": "key_file" if leak.rule == KEY_FILE_RULE else "secret",
                    "rule": leak.rule,
                    "path": leak.path,
                    "commit": commit[:12],
                    "n": len(leak.commits),
                    "in_head": in_head,
                    "generic": leak.rule in GENERIC_RULES,
                },
                tags=("secret", leak.rule),
            )
        repo = repo_id()
        metrics = self.metrics(
            {
                ("secret_count", repo): sum(leak.rule != KEY_FILE_RULE for leak in leaks),
                ("key_file_count", repo): sum(leak.rule == KEY_FILE_RULE for leak in leaks),
                ("secret_in_head_count", repo): in_head_count,
            }
        )
        return StepResult(
            metrics=metrics, findings=builder.build(), coverage=self.note("; ".join(notes)) if notes else None
        )
