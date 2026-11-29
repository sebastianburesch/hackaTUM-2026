"""FindingBuilder – the only way to create findings (Abschnitt 12.7).

- title and summary come exclusively from the rule's templates (Jinja2, ``StrictUndefined``)
- severity via ``default_severity`` and ``severity_rules`` (first matching rule wins), never hard-coded
- ``production_weight = 0.5`` when all spans lie in non-production code (``rules/filters/non_production.yaml``)
- the fingerprint is computed with ``domain/fingerprint.py``, never rebuilt by modules
"""

from collections.abc import Iterable, Mapping
from typing import Any

from app.contracts.modules import RULE_OWNERS, SHARED_RULE_EMITTERS
from app.domain.fingerprint import fingerprint, structural_anchor
from app.domain.models.common import CodeSpan, Dimension, Severity
from app.domain.models.facts import Fact
from app.domain.models.findings import Finding, FixSuggestion
from app.domain.models.graph import Edge
from app.domain.models.measures import MeasureAction
from app.domain.models.rules import RuleCatalog, RuleDef
from app.pipeline.rules import NonProductionFilter, template_environment

NON_PRODUCTION_WEIGHT = 0.5
"""[MVP: ``NON_PRODUCTION_WEIGHT``] Findings only in tests, examples, docs, scripts count half."""


class FindingBuildError(ValueError):
    pass


def production_weight_for(spans: Iterable[CodeSpan], filt: NonProductionFilter) -> float:
    paths = [_strip_repo(span) for span in spans]
    if paths and all(filt.is_non_production(p) for p in paths):
        return NON_PRODUCTION_WEIGHT
    return 1.0


def _strip_repo(span: CodeSpan) -> str:
    if span.repo and span.path.startswith(span.repo + "/"):
        return span.path[len(span.repo) + 1 :]
    return span.path


def _sorted_spans(spans: Iterable[CodeSpan]) -> tuple[CodeSpan, ...]:
    unique = {(s.repo, s.path, s.start_line, s.end_line, s.commit_sha): s for s in spans}
    return tuple(unique[k] for k in sorted(unique))


class FindingBuilder:
    def __init__(
        self,
        *,
        step_id: str,
        module_id: str,
        catalog: RuleCatalog,
        non_production: NonProductionFilter,
        scope: str,
    ) -> None:
        self._step_id = step_id
        self._module_id = module_id
        self._catalog = catalog
        self._filter = non_production
        self._scope = scope
        self._env = template_environment()
        self._items: dict[str, Finding] = {}

    def _render(self, template: str, variables: Mapping[str, Any]) -> str:
        return self._env.from_string(template).render(**variables).strip()

    def _severity(self, rule: RuleDef, variables: Mapping[str, Any]) -> Severity:
        for severity_rule in rule.severity_rules:
            if self._env.compile_expression(severity_rule.when)(**variables):
                return severity_rule.severity
        return rule.default_severity

    def add(
        self,
        *,
        rule_id: str,
        entities: Iterable[str],
        facts: Iterable[Fact] = (),
        edges: Iterable[Edge] = (),
        template_vars: Mapping[str, Any] | None = None,
        occurrences: Iterable[CodeSpan] = (),
        primary_span: CodeSpan | None = None,
        anchor: str | None = None,
        confidence: float | None = None,
        candidate: bool | None = None,
        fix_actions: Iterable[MeasureAction] = (),
        dimension: Dimension | None = None,
        tags: Iterable[str] = (),
    ) -> Finding:
        """Add one finding. ``anchor`` defaults to the structural anchor (sorted entity IDs); pass the anchors
        from ``app.domain.fingerprint`` for code-level, grouped, dependency, secret and contract findings."""
        rule = self._catalog.rule(rule_id)
        owner = RULE_OWNERS.get(rule_id)
        allowed = {owner} | SHARED_RULE_EMITTERS.get(rule_id, frozenset())
        if self._module_id not in allowed:
            raise FindingBuildError(f"module {self._module_id} may not emit {rule_id} (owner {owner})")
        if rule.dimension == "per_rule":
            if dimension is None:
                raise FindingBuildError(f"{rule_id} needs an explicit dimension (per_rule)")
            final_dimension = dimension
        else:
            if dimension is not None and dimension != rule.dimension:
                raise FindingBuildError(f"{rule_id} has the fixed dimension {rule.dimension}")
            final_dimension = Dimension(rule.dimension)

        entity_ids = tuple(sorted(set(entities)))
        if not entity_ids:
            raise FindingBuildError(f"{rule_id}: a finding needs at least one entity")
        edge_list = sorted({e.id: e for e in edges}.values(), key=lambda e: e.id)
        fact_list = tuple(sorted({f.id: f for f in facts}.values(), key=lambda f: f.id))
        occurrence_spans = _sorted_spans(occurrences)
        evidence = _sorted_spans(span for edge in edge_list for span in edge.evidence)
        fact_spans = _sorted_spans(span for fact in fact_list for span in fact.spans)
        if primary_span is None:
            for candidates in (occurrence_spans, evidence, fact_spans):
                if candidates:
                    primary_span = candidates[0]
                    break
        variables = dict(template_vars or {})
        title = self._render(rule.title_template, variables)
        summary = self._render(rule.summary_template, variables)
        fix = None
        if rule.fix is not None:
            fix = FixSuggestion(
                pattern=rule.fix.pattern,
                text=self._render(rule.fix.template, variables),
                actions=tuple(fix_actions),
            )
        all_spans = (
            [s for s in (primary_span,) if s is not None]
            + list(occurrence_spans)
            + list(evidence)
            + list(fact_spans)
        )
        fp = fingerprint(rule_id, anchor if anchor is not None else structural_anchor(entity_ids))
        if fp in self._items:
            raise FindingBuildError(f"{rule_id}: duplicate fingerprint {fp} in step {self._step_id}")
        finding = Finding(
            fingerprint=fp,
            rule_id=rule_id,
            module_id=self._module_id,
            scope="system" if rule.scope == "system" or self._scope == "system" else "repo",
            title=title,
            summary=summary,
            dimension=final_dimension,
            category=rule.category,
            tags=tuple(sorted(set(tags))),
            severity=self._severity(rule, variables),
            confidence=rule.confidence if confidence is None else confidence,
            is_candidate=rule.candidate if candidate is None else candidate,
            entity_ids=entity_ids,
            edge_ids=tuple(e.id for e in edge_list),
            primary_span=primary_span,
            facts=fact_list,
            occurrences=occurrence_spans,
            fix=fix,
            literature=rule.literature,
            production_weight=production_weight_for(all_spans, self._filter),
        )
        self._items[fp] = finding
        return finding

    def build(self) -> tuple[Finding, ...]:
        return tuple(self._items[k] for k in sorted(self._items))


class FindingBuilderFactory:
    def __init__(self, catalog: RuleCatalog, non_production: NonProductionFilter, analysis_kind: str) -> None:
        self._catalog = catalog
        self._filter = non_production
        self._kind = analysis_kind

    @property
    def non_production(self) -> NonProductionFilter:
        return self._filter

    def for_step(self, step: object) -> FindingBuilder:
        step_id = getattr(step, "id", None)
        module_id = getattr(step, "module_id", None)
        if not isinstance(step_id, str) or not isinstance(module_id, str):
            raise TypeError("for_step expects a PipelineStep")
        return FindingBuilder(
            step_id=step_id,
            module_id=module_id,
            catalog=self._catalog,
            non_production=self._filter,
            scope=self._kind,
        )
