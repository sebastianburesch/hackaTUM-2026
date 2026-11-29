"""``analyze.security.sast``: opengrep with the pinned opengrep-rules pack and SARIF output.

- rule folders per file extension, framework folders only if the framework occurs in the manifests
  (``rules/security/opengrep_dirs.yaml``) [MVP: ``RULE_DIRS``, ``_relevant``]
- only rules tagged ``security``; matches with ``LOW CONFIDENCE`` never become findings
  [MVP: ``CONFIDENCE_WEIGHT``]
- CWE and OWASP Top 10 from the rule tags; ``SEC-004`` grouped per rule and file
"""

import json
import re
from collections import defaultdict
from dataclasses import dataclass
from functools import cache
from pathlib import Path, PurePosixPath
from typing import Any

import yaml

from app.contracts.stages import Scope, Stage
from app.domain.fingerprint import grouped_anchor
from app.domain.ids import file_id, repo_id
from app.domain.models.common import CodeSpan, LineSpan
from app.domain.models.dependencies import ManifestIndex
from app.domain.models.inventory import FileInventory
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import StepParams, StepResult, ToolUnavailableError
from app.ports.tools import ToolFailed, ToolInvocation, ToolName
from app.steps.security._common import RULES_DIR, SecurityStep

RULE_PACK = RULES_DIR / "opengrep-rules"
PACK_MARKER = "opengrep-rules."
CONFIDENCE_WEIGHT = {"HIGH": 0.9, "MEDIUM": 0.6, "LOW": 0.3}
"""[MVP: ``CONFIDENCE_WEIGHT``] finding confidence per rule confidence tag; LOW is never a finding."""
MAX_OCCURRENCES = 20


class SastParams(StepParams):
    findings_limit: int = 40
    timeout_s: int = 900


@cache
def folder_config() -> dict[str, Any]:
    data: dict[str, Any] = yaml.safe_load((RULES_DIR / "opengrep_dirs.yaml").read_text(encoding="utf-8"))
    return data


def token_matches(token: str, names: set[str]) -> bool:
    token = token.lower()
    if re.fullmatch(r"[a-z0-9]+", token):
        pattern = re.compile(rf"(?:^|[-_./:@]){re.escape(token)}(?:$|[-_./:@])")
        return any(pattern.search(name) for name in names)
    return any(token in name for name in names)


def rule_folders(pack: Path, extensions: set[str], dependencies: set[str]) -> list[Path]:
    """Relevant rule folders of the pack for the repository's file extensions and declared dependencies."""
    config = folder_config()
    languages: dict[str, dict[str, Any]] = config.get("languages", {})
    frameworks: dict[str, list[str]] = config.get("frameworks", {})
    selected: set[Path] = set()
    for language, spec in sorted(languages.items()):
        if not extensions & set(spec.get("extensions", [])):
            continue
        for folder_language in (language, *spec.get("also", [])):
            base = pack / folder_language
            if not base.is_dir():
                continue
            always = set(languages.get(folder_language, {}).get("always", [])) | set(spec.get("always", []))
            for sub in sorted(p for p in base.iterdir() if p.is_dir()):
                tokens = frameworks.get(f"{folder_language}/{sub.name}", [sub.name])
                if sub.name in always or token_matches_any(tokens, dependencies):
                    selected.add(sub)
    return sorted(selected)


def token_matches_any(tokens: list[str], names: set[str]) -> bool:
    return any(token_matches(token, names) for token in tokens)


@dataclass(frozen=True)
class RuleInfo:
    key: str
    confidence: str | None
    security: bool
    cwe: tuple[str, ...]
    owasp: tuple[str, ...]
    level: str
    description: str


def short_rule_id(raw: str) -> str:
    """Rule IDs carry the dotted config path; keep the part inside the pack (``python.lang.security.…``)."""
    return raw.split(PACK_MARKER, 1)[1] if PACK_MARKER in raw else raw


def rule_info(rule: dict[str, Any]) -> RuleInfo:
    tags = [str(t) for t in (rule.get("properties") or {}).get("tags", [])]
    confidence = next((t.split()[0] for t in tags if t.endswith(" CONFIDENCE")), None)
    cwe = tuple(sorted({m.group(0) for t in tags for m in [re.match(r"CWE-\d+", t)] if m}))
    owasp = tuple(sorted({t.removeprefix("OWASP-") for t in tags if t.startswith("OWASP-") and ":2021" in t}))
    description = str((rule.get("fullDescription") or rule.get("shortDescription") or {}).get("text", ""))
    return RuleInfo(
        key=short_rule_id(str(rule.get("id", ""))),
        confidence=confidence,
        security="security" in tags,
        cwe=cwe,
        owasp=owasp,
        level=str((rule.get("defaultConfiguration") or {}).get("level", "warning")),
        description=description[:300],
    )


@register_step
class SecuritySast(SecurityStep):
    id = "analyze.security.sast"
    stage = Stage.ANALYZE
    scope = Scope.HEAD
    requires = ("inventory.files",)
    optional_requires = ("repo.profile", "deps.manifests", "model.modules")
    provides = ("metrics/analyze.security.sast", "findings/analyze.security.sast")
    optional = True
    tools = (ToolName.OPENGREP,)
    Params = SastParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, SastParams)
        if ctx.tools.version(ToolName.OPENGREP) is None:
            raise ToolUnavailableError(ToolName.OPENGREP)
        if ctx.workdir is None:
            return StepResult(coverage=self.note("no checkout available", status="not_applicable"))
        inventory = ctx.inputs.get("inventory.files", FileInventory)
        manifests = ctx.inputs.maybe("deps.manifests", ManifestIndex)
        dependencies = {
            name.lower()
            for manifest in (manifests.manifests if manifests else ())
            for name in (*(d.name for d in manifest.declared), manifest.published_name or "")
            if name
        }
        known = {f.path for f in inventory.analyzed()}
        extensions = {PurePosixPath(path).suffix.lower() for path in known}
        folders = rule_folders(RULE_PACK, extensions, dependencies)
        if not RULE_PACK.is_dir():
            return StepResult(
                coverage=self.note(
                    "opengrep rule pack not installed (rules/security/opengrep-rules)", "not_applicable"
                )
            )
        if not folders:
            return StepResult(
                metrics=self._metrics(0, 0),
                coverage=self.note("no language with SAST rules", "not_applicable"),
            )
        args = ["scan", "--sarif", "--quiet", "--disable-version-check", "--no-git-ignore", "--jobs", "2"]
        args += ["--max-target-bytes", "2000000", "--timeout", "30"]
        for folder in folders:
            args += ["--config", str(folder)]
        output = ctx.tools.run(
            ToolInvocation(
                tool=ToolName.OPENGREP,
                args=(*args, "."),
                cwd=ctx.workdir,
                timeout_s=params.timeout_s,
                max_output_bytes=128 * 1024 * 1024,
            )
        )
        if output.exit_code not in (0, 1):
            raise ToolFailed(ToolName.OPENGREP, output.exit_code, output.stderr[-4000:])
        return self.normalize(ctx, json.loads(output.stdout or b"{}"), known, params, folders)

    def normalize(
        self,
        ctx: StepContext,
        sarif: dict[str, Any],
        known: set[str],
        params: SastParams,
        folders: list[Path],
    ) -> StepResult:
        groups: dict[tuple[str, str], list[CodeSpan]] = defaultdict(list)
        infos: dict[str, RuleInfo] = {}
        low = 0
        for run in sarif.get("runs", []):
            rules = {
                str(r.get("id")): rule_info(r) for r in run.get("tool", {}).get("driver", {}).get("rules", [])
            }
            for result in run.get("results", []):
                info = rules.get(str(result.get("ruleId"))) or rule_info({"id": result.get("ruleId")})
                if not info.security:
                    continue
                if info.confidence not in ("HIGH", "MEDIUM"):
                    low += 1
                    continue
                for location in result.get("locations", [])[:1]:
                    physical = location.get("physicalLocation", {})
                    path = str(physical.get("artifactLocation", {}).get("uri", "")).removeprefix("./")
                    region = physical.get("region", {})
                    start = int(region.get("startLine", 1) or 1)
                    end = max(start, int(region.get("endLine", start) or start))
                    if path not in known:
                        continue
                    groups[(info.key, path)].append(ctx.span(path, LineSpan(start_line=start, end_line=end)))
                    infos[info.key] = info
        builder = ctx.findings.for_step(self)
        ranked = sorted(
            groups.items(),
            key=lambda item: (
                -CONFIDENCE_WEIGHT[infos[item[0][0]].confidence or "LOW"],
                -len(item[1]),
                item[0],
            ),
        )
        for (key, path), spans in ranked[: params.findings_limit]:
            info = infos[key]
            ident = file_id(path)
            builder.add(
                rule_id="SEC-004",
                entities=(ident,),
                anchor=grouped_anchor(key, ident),
                occurrences=spans[:MAX_OCCURRENCES],
                confidence=CONFIDENCE_WEIGHT[info.confidence or "LOW"],
                facts=(self.fact("sast_matches", ident, len(spans), f"{len(spans)} hits of {key}"),),
                template_vars={
                    "rule": key.rsplit(".", 1)[-1],
                    "rule_key": key,
                    "path": path,
                    "n": len(spans),
                    "cwe": ", ".join(info.cwe) or None,
                    "owasp": ", ".join(info.owasp) or None,
                    "level": info.level,
                    "confidence_label": info.confidence,
                    "description": info.description,
                },
                tags=("sast", *info.cwe),
            )
        matches = sum(len(spans) for spans in groups.values())
        note = None
        if len(groups) > params.findings_limit:
            note = self.note(
                f"{len(groups) - params.findings_limit} further code pattern groups only as a metric",
                rule_folders=len(folders),
            )
        return StepResult(metrics=self._metrics(matches, low), findings=builder.build(), coverage=note)

    def _metrics(self, matches: int, low: int) -> Any:
        repo = repo_id()
        return self.metrics({("sast_match_count", repo): matches, ("sast_low_confidence_count", repo): low})
