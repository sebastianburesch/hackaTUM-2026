"""``analyze.lint.<tool>`` (one step per tool) and ``analyze.lint_summary`` (BE-16).

Two modes per tool (Steckbrief BE-16):
- ``baseline``: our fixed configuration from ``rules/lint/<tool>/`` – comparable across repositories and points in
  time and the **only** mode used by ``quality.lint`` and the timeline;
- ``repo_config``: the repository's own configuration, only if the tool reads it without plugins or installation;
  otherwise the mode is skipped with a reason (2.1: script configs are never evaluated).

ESLint is never run (it needs the repository's ``node_modules``). Findings: one ``STD-001`` per (tool rule, module)
with all occurrences; metrics: violations, density per KLOC, conformance and per-rule counts.
"""

import posixpath
import re
import shutil
from abc import abstractmethod
from collections import Counter, defaultdict
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar, Literal

from pydantic import Field

from app.contracts.stages import Scope, Stage
from app.domain.fingerprint import grouped_anchor
from app.domain.models.analysis import LintRuleCount, LintSummary
from app.domain.models.common import Severity
from app.domain.models.findings import Finding
from app.domain.models.graph import ModulePartition
from app.domain.models.inventory import FileClass, FileInventory, InventoryFile, RepoProfile
from app.domain.models.metrics import MetricTable
from app.domain.models.parse import LocTable
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import PipelineStep, StepParams, StepResult, ToolUnavailableError
from app.ports.tools import ToolError, ToolInvocation, ToolName
from app.steps.quality._common import (
    LINT_RULES,
    REPO,
    code_lines,
    fact,
    lintable,
    metric_table,
    module_lookup,
    module_names,
    note,
    r6,
    span,
)
from app.steps.quality.lint_output import (
    PathResolver,
    RawIssue,
    parse_codeclimate,
    parse_sarif,
    parse_shellcheck,
    severity_map,
    short_rule,
)

Mode = Literal["baseline", "repo_config"]
RULE_ENTITY = "sym:lint:"
"""Entity prefix of per-rule metric rows: ``sym:lint:<tool>/<rule>``."""
SEVERITIES = (Severity.INFO, Severity.LOW, Severity.MEDIUM, Severity.HIGH, Severity.CRITICAL)
_SEVERITY_BY_RANK = {s.rank: s for s in SEVERITIES}


class LintParams(StepParams):
    modes: tuple[Mode, ...] = ("baseline", "repo_config")
    max_findings: int = Field(default=8, ge=0)
    """Per tool; with 7 tools this keeps lint far below the 100-findings budget of a report (Abnahme)."""
    min_occurrences: int = Field(default=3, ge=1)
    """A (rule, module) group needs at least this many violations to become a finding (most facts are dropped)."""
    max_occurrences: int = Field(default=50, ge=1)
    batch_size: int = Field(default=400, ge=1)
    """Files per invocation for tools that take file arguments."""
    timeout_s: int = Field(default=900, ge=10)


@dataclass(frozen=True)
class Issue:
    path: str
    line: int
    end_line: int
    rule: str
    severity: Severity
    message: str


@dataclass(frozen=True)
class ModeOutcome:
    mode: Mode
    issues: tuple[Issue, ...] = ()
    reason: str | None = None
    """Set when the mode did not run (not applicable or tool failure)."""


class LintStep(PipelineStep):
    """Base of all lint steps. Subclasses describe targets, invocations and the output format."""

    module_id: ClassVar[str] = "be-16"
    stage = Stage.ANALYZE
    scope = Scope.SNAPSHOT
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("inventory.files",)
    optional_requires: ClassVar[tuple[str, ...]] = ("model.modules", "repo.profile", "metrics.loc")
    optional: ClassVar[bool] = True
    Params: ClassVar[type[StepParams]] = LintParams

    tool: ClassVar[ToolName]
    key: ClassVar[str]
    """Short tool key (``ruff``, ``editorconfig``…), equal to the step-ID suffix."""
    ok_exit_codes: ClassVar[frozenset[int]] = frozenset({0, 1})
    no_targets_reason: ClassVar[str]
    output_format: ClassVar[Literal["sarif", "shellcheck", "codeclimate"]] = "sarif"
    confidence: ClassVar[float] = 1.0
    config_names: ClassVar[tuple[str, ...]] = ()
    """Repository config files (exact paths or ``*/name``) that enable ``repo_config``."""
    takes_files: ClassVar[bool] = False
    """True: targets are passed as arguments (batched); False: the tool scans ``.`` itself."""

    # --- subclass hooks --------------------------------------------------------------------------------------
    @abstractmethod
    def is_target(self, file: InventoryFile) -> bool: ...

    @abstractmethod
    def baseline_args(self, config_dir: Path) -> tuple[str, ...] | None:
        """Arguments for the baseline mode (``None`` = the tool has no baseline mode)."""

    @abstractmethod
    def repo_args(self, config_path: str) -> tuple[str, ...]: ...

    def baseline_unsupported_reason(self) -> str:
        return "kein Baseline-Modus"

    def repo_config_blocker(self, ctx: StepContext, config_path: str) -> str | None:
        """Reason why the repository config cannot be read without execution/plugins (``None`` = fine)."""
        return None

    # --- shared flow -----------------------------------------------------------------------------------------
    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, LintParams)
        inventory = ctx.inputs.get("inventory.files", FileInventory)
        targets = sorted(f.path for f in lintable(inventory) if self.is_target(f))
        if not targets:
            return StepResult(coverage=note(self, "not_applicable", self.no_targets_reason))
        if ctx.tools.version(self.tool) is None:
            raise ToolUnavailableError(self.tool)
        if ctx.workdir is None:
            return StepResult(coverage=note(self, "not_applicable", "kein Checkout verfügbar"))
        profile = ctx.inputs.maybe("repo.profile", RepoProfile)
        resolver = PathResolver(targets)
        outcomes = [
            self._run_mode(ctx, params, mode, targets, inventory, profile, resolver) for mode in params.modes
        ]
        ran = [o for o in outcomes if o.reason is None]
        partition = ctx.inputs.maybe("model.modules", ModulePartition)
        loc = code_lines(ctx.inputs.maybe("metrics.loc", LocTable))
        rows = self._metrics(outcomes, targets, loc, module_lookup(partition))
        findings_from = next((o for o in ran if o.mode == "baseline"), ran[0] if ran else None)
        findings = self._findings(ctx, params, findings_from, partition) if findings_from is not None else ()
        skipped = {o.mode: o.reason for o in outcomes if o.reason is not None}
        message = "; ".join(f"{mode}: {reason}" for mode, reason in sorted(skipped.items()))
        coverage = None
        if not ran:
            coverage = note(self, "not_applicable", message or "kein Modus ausführbar")
        elif any(o.mode == "baseline" and o.reason for o in outcomes) and "baseline" in params.modes:
            coverage = note(self, "reduced", f"nur repo_config ausgewertet ({message})")
        return StepResult(
            findings=findings, metrics=metric_table(self.id, rows), coverage=coverage, message=message
        )

    def _config_path(self, inventory: FileInventory, profile: RepoProfile | None) -> str | None:
        if profile is not None:
            declared = sorted(
                s.path
                for s in profile.declared_standards
                if s.tool == self.key and s.readable_without_execution
            )
            if declared:
                return declared[0]
        paths = [f.path for f in inventory.files]
        for name in self.config_names:
            if name.startswith("*/"):
                match = sorted(p for p in paths if p == name[2:] or p.endswith(name[1:]))
                if match:
                    return match[0]
            elif name in paths:
                return name
        return None

    def _run_mode(
        self,
        ctx: StepContext,
        params: LintParams,
        mode: Mode,
        targets: Sequence[str],
        inventory: FileInventory,
        profile: RepoProfile | None,
        resolver: PathResolver,
    ) -> ModeOutcome:
        if mode == "baseline":
            config_dir = ctx.scratch / "lint" / self.key
            if config_dir.exists():
                shutil.rmtree(config_dir)
            source = LINT_RULES / self.key
            if source.is_dir():
                shutil.copytree(source, config_dir)
            else:
                config_dir.mkdir(parents=True)
            args = self.baseline_args(config_dir)
            if args is None:
                return ModeOutcome(mode, reason=self.baseline_unsupported_reason())
        else:
            config = self._config_path(inventory, profile)
            if config is None:
                return ModeOutcome(mode, reason="keine lesbare Repo-Konfiguration")
            blocker = self.repo_config_blocker(ctx, config)
            if blocker is not None:
                return ModeOutcome(mode, reason=blocker)
            args = self.repo_args(config)
        try:
            raw = self._invoke(ctx, params, args, targets, resolver)
        except (ToolError, ValueError) as exc:
            if mode == "baseline":
                raise
            return ModeOutcome(mode, reason=f"Repo-Konfiguration nicht auswertbar: {str(exc)[:200]}")
        severities = severity_map()
        issues = {
            Issue(
                r.path,
                r.line,
                r.end_line,
                rule := short_rule(self.key, r.rule),
                severities.severity(self.key, rule, r.level),
                r.message,
            )
            for r in raw
        }
        return ModeOutcome(mode, tuple(sorted(issues, key=lambda i: (i.path, i.line, i.rule, i.message))))

    def _invoke(
        self,
        ctx: StepContext,
        params: LintParams,
        args: tuple[str, ...],
        targets: Sequence[str],
        resolver: PathResolver,
    ) -> list[RawIssue]:
        assert ctx.workdir is not None
        batches = (
            [tuple(targets[i : i + params.batch_size]) for i in range(0, len(targets), params.batch_size)]
            if self.takes_files
            else [(".",)]
        )
        parse: Callable[[bytes, Callable[[str], str | None]], list[RawIssue]] = {
            "sarif": parse_sarif,
            "shellcheck": parse_shellcheck,
            "codeclimate": parse_codeclimate,
        }[self.output_format]
        issues: list[RawIssue] = []
        for batch in batches:
            invocation = ToolInvocation(
                tool=self.tool, args=(*args, *batch), cwd=ctx.workdir, timeout_s=params.timeout_s
            )
            output = ctx.tools.run(invocation)
            if output.exit_code not in self.ok_exit_codes:
                tail = output.stderr[-2000:].decode("utf-8", errors="replace")
                raise ValueError(f"{self.tool.value} exit code {output.exit_code}: {tail}")
            issues.extend(parse(output.stdout, resolver))
        return issues

    def _metrics(
        self,
        outcomes: Sequence[ModeOutcome],
        targets: Sequence[str],
        loc: dict[str, int],
        module_of: Callable[[str], str | None],
    ) -> list[tuple[str, str, float | None]]:
        rows: list[tuple[str, str, float | None]] = []
        kloc = sum(loc.get(p, 0) for p in targets) / 1000
        for outcome in outcomes:
            if outcome.reason is not None:
                continue
            suffix = "" if outcome.mode == "baseline" else "_repo_config"
            issues = outcome.issues
            dirty = {i.path for i in issues}
            rows += [
                (f"lint_violations{suffix}", REPO, float(len(issues))),
                (f"lint_density{suffix}", REPO, len(issues) / kloc if kloc > 0 else None),
                (f"lint_conformance{suffix}", REPO, 1 - len(dirty) / len(targets)),
            ]
            if outcome.mode != "baseline":
                continue
            rows.append(("lint_files_checked", REPO, float(len(targets))))
            per_module: Counter[str] = Counter()
            for issue in issues:
                module = module_of(issue.path)
                if module is not None:
                    per_module[module] += 1
            rows += [("lint_violations", m, float(c)) for m, c in per_module.items()]
            per_rule: dict[str, list[Issue]] = defaultdict(list)
            for issue in issues:
                per_rule[issue.rule].append(issue)
            for rule, items in per_rule.items():
                entity = f"{RULE_ENTITY}{self.key}/{rule}"
                rows.append(("lint_rule_violations", entity, float(len(items))))
                rows.append(("lint_rule_severity", entity, float(max(i.severity.rank for i in items))))
        return rows

    def _findings(
        self,
        ctx: StepContext,
        params: LintParams,
        outcome: ModeOutcome,
        partition: ModulePartition | None,
    ) -> tuple[Finding, ...]:
        module_of = module_lookup(partition)
        names = module_names(partition)
        groups: dict[tuple[str, str], list[Issue]] = defaultdict(list)
        for issue in outcome.issues:
            groups[(issue.rule, module_of(issue.path) or REPO)].append(issue)
        ranked = sorted(
            (g for g in groups.items() if len(g[1]) >= params.min_occurrences),
            key=lambda g: (-max(i.severity.rank for i in g[1]), -len(g[1]), g[0]),
        )[: params.max_findings]
        fb = ctx.findings.for_step(self)
        for (rule, module), items in ranked:
            occurrences = tuple(
                span(ctx, i.path, i.line, i.end_line) for i in items[: params.max_occurrences]
            )
            severity = _SEVERITY_BY_RANK[max(i.severity.rank for i in items)]
            files = sorted({i.path for i in items})
            label = f"{len(items)} Verstöße gegen {self.key}/{rule} in {len(files)} Dateien"
            facts = (
                fact(
                    self,
                    "lint_rule_violations",
                    f"{RULE_ENTITY}{self.key}/{rule}" if module == REPO else module,
                    len(items),
                    label,
                    unit="violations",
                    spans=occurrences[:5],
                    tool=self.tool.value,
                ),
            )
            fb.add(
                rule_id="STD-001",
                entities=(module,),
                facts=facts,
                occurrences=occurrences,
                anchor=grouped_anchor(f"{self.key}/{rule}", module),
                template_vars={
                    "tool": self.key,
                    "rule": rule,
                    "message": items[0].message[:160],
                    "count": len(items),
                    "files": len(files),
                    "module": names.get(module, "Repository"),
                    "lint_severity": severity.value,
                    "mode": outcome.mode,
                },
                confidence=self.confidence,
                tags=("lint", self.key, outcome.mode),
            )
        return fb.build()


# --- tools --------------------------------------------------------------------------------------------------

_DOCKERFILE = re.compile(r"(^|/)(Dockerfile|Containerfile)(\.[^/]+)?$|\.dockerfile$", re.I)


def _ext(path: str) -> str:
    return posixpath.splitext(path)[1].lower()


def _is_code(file: InventoryFile) -> bool:
    return file.file_class in (FileClass.SOURCE, FileClass.TEST)


@register_step
class RuffLint(LintStep):
    """``ruff check --output-format sarif`` [VERIFIZIEREN: ruff 0.17.4 ``--help``: ``--isolated`` and ``--config``
    are mutually exclusive; an explicit ``--config`` file already disables configuration discovery]."""

    id: ClassVar[str] = "analyze.lint.ruff"
    provides: ClassVar[tuple[str, ...]] = ("metrics/analyze.lint.ruff", "findings/analyze.lint.ruff")
    tool = ToolName.RUFF
    tools: ClassVar[tuple[ToolName, ...]] = (ToolName.RUFF,)
    key = "ruff"
    no_targets_reason = "keine Python-Dateien"
    config_names = ("ruff.toml", ".ruff.toml")

    def is_target(self, file: InventoryFile) -> bool:
        return _is_code(file) and (file.language == "python" or _ext(file.path) in (".py", ".pyi"))

    def baseline_args(self, config_dir: Path) -> tuple[str, ...]:
        return (
            "check",
            "--config",
            str(config_dir / "ruff.toml"),
            "--output-format",
            "sarif",
            "--exit-zero",
            "--no-cache",
        )

    def repo_args(self, config_path: str) -> tuple[str, ...]:
        return ("check", "--config", config_path, "--output-format", "sarif", "--exit-zero", "--no-cache")


@register_step
class PmdLint(LintStep):
    """``pmd check -d . -R <ruleset> -f sarif`` without auxiliary classpath (type resolution incomplete →
    confidence 0.8) [VERIFIZIEREN: PMD 7.29.0 ``check --help``]."""

    id: ClassVar[str] = "analyze.lint.pmd"
    provides: ClassVar[tuple[str, ...]] = ("metrics/analyze.lint.pmd", "findings/analyze.lint.pmd")
    tool = ToolName.PMD
    tools: ClassVar[tuple[ToolName, ...]] = (ToolName.PMD,)
    key = "pmd"
    no_targets_reason = "keine Java-Dateien"
    confidence = 0.8
    ok_exit_codes = frozenset({0, 4, 5})
    config_names = ("pmd.xml", "pmd-ruleset.xml", "ruleset.xml", "*/pmd/ruleset.xml", "*/pmd/pmd.xml")

    def is_target(self, file: InventoryFile) -> bool:
        return _is_code(file) and (file.language == "java" or _ext(file.path) == ".java")

    def _args(self, ruleset: str) -> tuple[str, ...]:
        return (
            "check",
            "--no-cache",
            "--no-progress",
            "--no-fail-on-violation",
            "--no-fail-on-error",
            "-f",
            "sarif",
            "-R",
            ruleset,
            "-d",
        )

    def baseline_args(self, config_dir: Path) -> tuple[str, ...]:
        return self._args(str(config_dir / "ruleset.xml"))

    def repo_args(self, config_path: str) -> tuple[str, ...]:
        return self._args(config_path)

    def repo_config_blocker(self, ctx: StepContext, config_path: str) -> str | None:
        text = ctx.read_source(config_path).decode("utf-8", errors="replace")
        if re.search(r'class\s*=\s*"(?!net\.sourceforge\.pmd\.)', text):
            return "Ruleset nutzt eigene Regelklassen (bräuchte den Klassenpfad des Repos)"
        return None


@register_step
class CheckstyleLint(LintStep):
    """``checkstyle -c <config> -f sarif .`` [VERIFIZIEREN: Checkstyle 14.4.0 CLI ``-f sarif``]. The exit code is
    the number of errors, so every exit code with parsable output is accepted."""

    id: ClassVar[str] = "analyze.lint.checkstyle"
    provides: ClassVar[tuple[str, ...]] = (
        "metrics/analyze.lint.checkstyle",
        "findings/analyze.lint.checkstyle",
    )
    tool = ToolName.CHECKSTYLE
    tools: ClassVar[tuple[ToolName, ...]] = (ToolName.CHECKSTYLE,)
    key = "checkstyle"
    no_targets_reason = "keine Java-Dateien"
    ok_exit_codes = frozenset(range(0, 255))
    config_names = ("checkstyle.xml", "*/checkstyle/checkstyle.xml", "*/checkstyle.xml")

    def is_target(self, file: InventoryFile) -> bool:
        return _is_code(file) and (file.language == "java" or _ext(file.path) == ".java")

    def baseline_args(self, config_dir: Path) -> tuple[str, ...]:
        return ("-c", str(config_dir / "checkstyle.xml"), "-f", "sarif")

    def repo_args(self, config_path: str) -> tuple[str, ...]:
        return ("-c", config_path, "-f", "sarif")

    def repo_config_blocker(self, ctx: StepContext, config_path: str) -> str | None:
        text = ctx.read_source(config_path).decode("utf-8", errors="replace")
        if "${" in text:
            return "Konfiguration nutzt Build-Properties (${…}), die nur der Build setzt"
        return None


@register_step
class BiomeLint(LintStep):
    """``biome lint --reporter=sarif`` with our ``biome.json`` [VERIFIZIEREN: Biome 2.6.6 ``lint --help``:
    reporter ``sarif``, ``--config-path``; ``rules.recommended`` is deprecated in favour of ``rules.preset``]."""

    id: ClassVar[str] = "analyze.lint.biome"
    provides: ClassVar[tuple[str, ...]] = ("metrics/analyze.lint.biome", "findings/analyze.lint.biome")
    tool = ToolName.BIOME
    tools: ClassVar[tuple[ToolName, ...]] = (ToolName.BIOME,)
    key = "biome"
    no_targets_reason = "keine JavaScript-/TypeScript-Dateien"
    config_names = ("biome.json", "biome.jsonc")

    def is_target(self, file: InventoryFile) -> bool:
        return _is_code(file) and _ext(file.path) in (
            ".js",
            ".jsx",
            ".mjs",
            ".cjs",
            ".ts",
            ".tsx",
            ".mts",
            ".cts",
        )

    def _args(self, config: str) -> tuple[str, ...]:
        return (
            "lint",
            f"--config-path={config}",
            "--reporter=sarif",
            "--max-diagnostics=none",
            "--colors=off",
        )

    def baseline_args(self, config_dir: Path) -> tuple[str, ...]:
        return self._args(str(config_dir))

    def repo_args(self, config_path: str) -> tuple[str, ...]:
        return self._args(posixpath.dirname(config_path) or ".")

    def repo_config_blocker(self, ctx: StepContext, config_path: str) -> str | None:
        text = ctx.read_source(config_path).decode("utf-8", errors="replace")
        if re.search(r'"(extends|plugins)"\s*:', text):
            return "Konfiguration nutzt extends/plugins (bräuchte installierte Pakete)"
        return None


@register_step
class ShellcheckLint(LintStep):
    """``shellcheck -f json1`` with ``--rcfile`` (baseline) [VERIFIZIEREN: ShellCheck 0.11.0 ``--help``]."""

    id: ClassVar[str] = "analyze.lint.shellcheck"
    provides: ClassVar[tuple[str, ...]] = (
        "metrics/analyze.lint.shellcheck",
        "findings/analyze.lint.shellcheck",
    )
    tool = ToolName.SHELLCHECK
    tools: ClassVar[tuple[ToolName, ...]] = (ToolName.SHELLCHECK,)
    key = "shellcheck"
    no_targets_reason = "keine Shell-Skripte"
    output_format = "shellcheck"
    takes_files = True
    config_names = (".shellcheckrc",)

    def is_target(self, file: InventoryFile) -> bool:
        return file.file_class is not FileClass.DOCS and (
            file.language in ("shell", "bash", "sh") or _ext(file.path) in (".sh", ".bash")
        )

    def baseline_args(self, config_dir: Path) -> tuple[str, ...]:
        return ("-f", "json1", "--rcfile", str(config_dir / "shellcheckrc"), "-S", "style")

    def repo_args(self, config_path: str) -> tuple[str, ...]:
        return ("-f", "json1", "--rcfile", config_path, "-S", "style")


@register_step
class HadolintLint(LintStep):
    """``hadolint -f sarif --no-fail`` [VERIFIZIEREN: hadolint 2.15.1 ``--help``]."""

    id: ClassVar[str] = "analyze.lint.hadolint"
    provides: ClassVar[tuple[str, ...]] = ("metrics/analyze.lint.hadolint", "findings/analyze.lint.hadolint")
    tool = ToolName.HADOLINT
    tools: ClassVar[tuple[ToolName, ...]] = (ToolName.HADOLINT,)
    key = "hadolint"
    no_targets_reason = "keine Dockerfiles"
    takes_files = True
    config_names = (".hadolint.yaml", ".hadolint.yml")

    def is_target(self, file: InventoryFile) -> bool:
        return file.file_class is not FileClass.DOCS and bool(_DOCKERFILE.search(file.path))

    def baseline_args(self, config_dir: Path) -> tuple[str, ...]:
        return ("-c", str(config_dir / "hadolint.yaml"), "-f", "sarif", "--no-fail", "--no-color")

    def repo_args(self, config_path: str) -> tuple[str, ...]:
        return ("-c", config_path, "-f", "sarif", "--no-fail", "--no-color")


@register_step
class EditorconfigLint(LintStep):
    """``editorconfig-checker -f codeclimate <files>`` – checks files against the repository's ``.editorconfig``,
    so only ``repo_config`` exists [VERIFIZIEREN: editorconfig-checker 4.0.2 ``-help``; without file arguments it
    would call git itself, so files are always passed]."""

    id: ClassVar[str] = "analyze.lint.editorconfig"
    provides: ClassVar[tuple[str, ...]] = (
        "metrics/analyze.lint.editorconfig",
        "findings/analyze.lint.editorconfig",
    )
    tool = ToolName.EDITORCONFIG_CHECKER
    tools: ClassVar[tuple[ToolName, ...]] = (ToolName.EDITORCONFIG_CHECKER,)
    key = "editorconfig"
    no_targets_reason = "keine Quelldateien"
    output_format = "codeclimate"
    takes_files = True
    config_names = (".editorconfig",)

    def is_target(self, file: InventoryFile) -> bool:
        return file.file_class in (FileClass.SOURCE, FileClass.TEST, FileClass.CONFIG)

    def baseline_args(self, config_dir: Path) -> None:
        return None

    def baseline_unsupported_reason(self) -> str:
        return "prüft nur gegen die .editorconfig des Repos (kein Baseline-Modus)"

    def repo_args(self, config_path: str) -> tuple[str, ...]:
        return ("-no-color", "-f", "codeclimate")


LINT_STEPS: tuple[type[LintStep], ...] = (
    RuffLint,
    PmdLint,
    CheckstyleLint,
    BiomeLint,
    ShellcheckLint,
    HadolintLint,
    EditorconfigLint,
)


# --- summary --------------------------------------------------------------------------------------------------


class LintSummaryParams(StepParams):
    top_rules: int = Field(default=10, ge=1)


@register_step
class LintSummaryStep(PipelineStep):
    """``quality.lint``: baseline-mode totals, lint density per KLOC by severity and the top rules over all tools.
    Tools without baseline result are listed with the reason from the run's coverage notes."""

    id: ClassVar[str] = "analyze.lint_summary"
    module_id: ClassVar[str] = "be-16"
    stage = Stage.ANALYZE
    scope = Scope.SNAPSHOT
    version: ClassVar[str] = "1"
    requires: ClassVar[tuple[str, ...]] = ("inventory.files",)
    optional_requires: ClassVar[tuple[str, ...]] = ("metrics/analyze.lint.*", "metrics.loc")
    provides: ClassVar[tuple[str, ...]] = ("quality.lint",)
    Params: ClassVar[type[StepParams]] = LintSummaryParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, LintSummaryParams)
        inventory = ctx.inputs.get("inventory.files", FileInventory)
        tables = {
            key.removeprefix("metrics/analyze.lint."): model
            for key, model in ctx.inputs.glob("metrics/analyze.lint.*", MetricTable).items()
        }
        notes = {
            n.step_id.removeprefix("analyze.lint."): n.reason
            for n in ctx.run.coverage_notes
            if n.step_id.startswith("analyze.lint.")
        }
        tools: list[str] = []
        not_applicable: dict[str, str] = {}
        counts: list[LintRuleCount] = []
        by_severity: Counter[Severity] = Counter()
        for step in LINT_STEPS:
            table = tables.get(step.key)
            checked = table.repo_value("lint_files_checked") if table is not None else None
            if table is None or checked is None:
                not_applicable[step.key] = notes.get(step.key, "nicht ausgeführt")
                continue
            tools.append(step.key)
            rule_counts = table.values("lint_rule_violations")
            rule_severity = table.values("lint_rule_severity")
            for entity, count in rule_counts.items():
                severity = _SEVERITY_BY_RANK[int(rule_severity.get(entity) or 0)]
                rule = entity.removeprefix(f"{RULE_ENTITY}{step.key}/")
                counts.append(
                    LintRuleCount(tool=step.key, rule=rule, severity=severity, count=int(count or 0))
                )
                by_severity[severity] += int(count or 0)
        loc = code_lines(ctx.inputs.maybe("metrics.loc", LocTable))
        kloc = sum(loc.get(f.path, 0) for f in inventory.analyzed()) / 1000
        density = {s: r6(by_severity[s] / kloc) for s in SEVERITIES if by_severity[s]} if kloc > 0 else {}
        summary = LintSummary(
            mode="baseline",
            tools=tuple(tools),
            tools_not_applicable=dict(sorted(not_applicable.items())),
            density_per_kloc=density,
            top_rules=tuple(sorted(counts, key=lambda c: (-c.count, -c.severity.rank, c.tool, c.rule)))[
                : params.top_rules
            ],
            total=sum(by_severity.values()),
        )
        return StepResult(artifacts={"quality.lint": summary})
