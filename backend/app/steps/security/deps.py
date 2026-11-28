"""``analyze.security.deps``: known vulnerabilities in dependencies with reachability and priority.

Data path (deliberate, see ``docs/modules/be-18.md``): the package list is the BE-08 SBOM (``deps.inventory``, syft
over manifests and lockfiles); advisories come from the OSV database through ``ctx.data`` (data source ``osv``), i.e.
the same database ``osv-scanner`` uses, but snapshotted once per analysis (Abschnitt 9.7) and switched off by
``OFFLINE_MODE``. Running ``osv-scanner`` itself would query osv.dev from inside the tool, outside the snapshot
port, so the result would neither be reproducible nor show its "Datenstand".

Enrichment: EPSS (``epss``) and CISA KEV (``kev``), also as data snapshots.

Reachability (three stages, each with a confidence):
- ``declared``: only in a manifest/lockfile
- ``imported``: an external import specifier matches (npm exact, Go module prefix, PyPI normalized name or
  ``rules/security/pypi_import_names.yaml``, Maven groupId prefix with low confidence); imports that are all
  type-only are erased at runtime and do not count
- ``symbol_reached``: an affected symbol of the advisory is imported by name or referenced as a type in an
  importing file (``syntax.files``)

Priority (project formula, heuristic:be-18): ``cvss_norm × (0.5 + 0.5·epss) × (kev ? 1.5 : 1) × reach_factor`` with
reach_factor declared 0.3, imported 0.8, symbol_reached 1.0.
"""

import json
import re
from collections import defaultdict
from dataclasses import dataclass, field
from functools import cache
from typing import Any

import yaml
from pydantic import BaseModel

from app.contracts.stages import Scope, Stage
from app.domain.fingerprint import dependency_anchor
from app.domain.ids import dependency_id, file_id, repo_id
from app.domain.models.analysis import Reachability, Vulnerability, VulnTable
from app.domain.models.common import CodeSpan, LineSpan, Severity
from app.domain.models.dependencies import DependencyInventory, ManifestIndex, Package
from app.domain.models.findings import Finding
from app.domain.models.parse import ExternalPackageUsage, ExternalUsage
from app.domain.models.syntax import SyntaxIndex
from app.pipeline.context import StepContext
from app.pipeline.registry import register_step
from app.pipeline.step import StepParams, StepResult
from app.ports.services import DataSnapshot, DataUnavailable
from app.steps.security._common import RULES_DIR, SecurityStep, severity_band
from app.steps.security.cvss import base_score_v3

OSV_ECOSYSTEM = {
    "npm": "npm",
    "pypi": "PyPI",
    "maven": "Maven",
    "gradle": "Maven",
    "go": "Go",
    "cargo": "crates.io",
    "nuget": "NuGet",
    "composer": "Packagist",
    "rubygems": "RubyGems",
}
EXACT_VERSION = re.compile(r"^v?\d+(?:\.\d+)*(?:[-+._][A-Za-z0-9.+_-]+)?$")
CVE = re.compile(r"^CVE-\d{4}-\d{4,}$")

# heuristic:be-18 – reachability factors (Steckbrief) and stage confidences
REACH_FACTOR: dict[str, float] = {"declared": 0.3, "imported": 0.8, "symbol_reached": 1.0}
CONFIDENCE_NPM_GO = 0.95
CONFIDENCE_PYPI_NAME = 0.9
CONFIDENCE_PYPI_MAP = 0.8
CONFIDENCE_MAVEN_GROUP = 0.5
CONFIDENCE_SYMBOL = 0.9
CONFIDENCE_DECLARED = 0.7
"""Declared-only can still be used via unresolved or dynamic imports."""
CONFIDENCE_DECLARED_NO_IMPORT_DATA = 0.3
BAND_SCORE = {Severity.CRITICAL: 9.5, Severity.HIGH: 8.0, Severity.MEDIUM: 5.5, Severity.LOW: 2.5}
"""cvss_norm fallback when an advisory has no computable CVSS v3 score (band midpoint)."""
MAX_IMPORTERS = 20


class DepsParams(StepParams):
    private_packages: frozenset[str] = frozenset()
    """``<ecosystem>:<name>`` (or a Maven groupId prefix ``maven:<group>``) never sent to OSV."""


class CveQuery(BaseModel):
    cves: tuple[str, ...]


class OsvPackage(BaseModel):
    ecosystem: str
    name: str
    version: str


class OsvQuery(BaseModel):
    packages: tuple[OsvPackage, ...]


def normal_pypi(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


@cache
def pypi_import_names() -> dict[str, tuple[str, ...]]:
    raw = yaml.safe_load((RULES_DIR / "pypi_import_names.yaml").read_text(encoding="utf-8")) or {}
    return {normal_pypi(k): tuple(str(v).split(".")[0] for v in values) for k, values in raw.items()}


def specifier_match(ecosystem: str, package: str, specifier: str) -> float | None:
    """Confidence that an external import specifier belongs to ``package`` (``None`` = no match)."""
    if ecosystem == "npm":
        return CONFIDENCE_NPM_GO if specifier.lower() == package.lower() else None
    if ecosystem == "go":
        return CONFIDENCE_NPM_GO if specifier == package or specifier.startswith(package + "/") else None
    if ecosystem == "pypi":
        top = specifier.split(".", 1)[0]
        if normal_pypi(top) == normal_pypi(package):
            return CONFIDENCE_PYPI_NAME
        return CONFIDENCE_PYPI_MAP if top in pypi_import_names().get(normal_pypi(package), ()) else None
    if ecosystem in ("maven", "gradle"):
        group = package.split(":", 1)[0]
        if specifier == group or specifier.startswith(group + "."):
            return CONFIDENCE_MAVEN_GROUP
    return None


def usage_ecosystem(ecosystem: str) -> str:
    return "maven" if ecosystem == "gradle" else ecosystem


def version_key(text: str) -> tuple[tuple[int, str], ...]:
    return tuple((int(p), "") if p.isdigit() else (-1, p) for p in re.split(r"[.\-+]", text))


@dataclass
class Advisory:
    """An alias group of OSV records for one package version."""

    ids: set[str]
    records: list[dict[str, Any]] = field(default_factory=list)

    @property
    def osv_id(self) -> str:
        own = sorted(i for i in self.ids if not i.startswith(("GHSA-", "CVE-")))
        return own[0] if own else sorted(self.ids)[0]

    @property
    def aliases(self) -> tuple[str, ...]:
        every = set(self.ids)
        for record in self.records:
            every.update(record.get("aliases", []))
        every.discard(self.osv_id)
        return tuple(sorted(every))

    @property
    def cves(self) -> tuple[str, ...]:
        return tuple(i for i in sorted({self.osv_id, *self.aliases}) if CVE.fullmatch(i))

    def cvss(self) -> float | None:
        scores = [
            score
            for record in self.records
            for entry in record.get("severity", [])
            if isinstance(entry, dict) and str(entry.get("type", "")).startswith("CVSS_V3")
            for score in (base_score_v3(str(entry.get("score", ""))),)
            if score is not None
        ]
        return max(scores) if scores else None

    def label(self) -> str | None:
        labels = sorted(
            {str(r.get("database_specific", {}).get("severity")) for r in self.records} - {"None"},
            key=lambda s: -severity_band(None, s).rank,
        )
        return labels[0] if labels else None

    def affected(self, ecosystem: str, package: str) -> list[dict[str, Any]]:
        wanted = OSV_ECOSYSTEM[ecosystem]
        same = normal_pypi if ecosystem == "pypi" else (str.lower if ecosystem == "npm" else str)
        return [
            item
            for record in self.records
            for item in record.get("affected", [])
            if item.get("package", {}).get("ecosystem") == wanted
            and same(str(item.get("package", {}).get("name", ""))) == same(package)
        ]

    def fixed(self, ecosystem: str, package: str) -> tuple[str, ...]:
        found = {
            str(event["fixed"])
            for item in self.affected(ecosystem, package)
            for rng in item.get("ranges", [])
            if rng.get("type") in ("SEMVER", "ECOSYSTEM")
            for event in rng.get("events", [])
            if "fixed" in event
        }
        return tuple(sorted(found, key=version_key))

    def symbols(self, ecosystem: str, package: str) -> set[str]:
        names: set[str] = set()
        for item in self.affected(ecosystem, package):
            specific = item.get("ecosystem_specific") or {}
            for entry in specific.get("imports", []) or []:
                names.update(str(s).rsplit(".", 1)[-1] for s in entry.get("symbols", []) or [])
            for function in specific.get("affected_functions", []) or []:
                names.add(str(function).rsplit(".", 1)[-1])
        return names


def group_advisories(ids: list[str], records: dict[str, dict[str, Any]]) -> list[Advisory]:
    """Union of OSV records that alias each other (e.g. ``PYSEC-…`` and ``GHSA-…`` for the same CVE)."""
    groups: list[Advisory] = []
    for vid in sorted(ids):
        record = records.get(vid)
        if record is None:
            continue
        names = {vid, *record.get("aliases", [])}
        merged = [
            g for g in groups if g.ids & names or any(names & set(r.get("aliases", [])) for r in g.records)
        ]
        target = Advisory(ids=set())
        for group in merged:
            groups.remove(group)
            target.ids |= group.ids
            target.records.extend(group.records)
        target.ids.add(vid)
        target.records.append(record)
        groups.append(target)
    return sorted(groups, key=lambda g: g.osv_id)


@dataclass(frozen=True)
class Reach:
    stage: Reachability
    confidence: float
    importers: tuple[CodeSpan, ...]


def reachability(
    package: Package,
    symbols: set[str],
    usage: ExternalUsage | None,
    syntax: SyntaxIndex | None,
) -> Reach:
    if usage is None:
        return Reach("declared", CONFIDENCE_DECLARED_NO_IMPORT_DATA, ())
    matches: list[tuple[float, ExternalPackageUsage]] = []
    for item in usage.packages:
        if item.ecosystem != usage_ecosystem(package.ecosystem) or item.type_only_share >= 1.0:
            continue
        confidence = specifier_match(package.ecosystem, package.name, item.name)
        if confidence is not None:
            matches.append((confidence, item))
    if not matches:
        return Reach("declared", CONFIDENCE_DECLARED, ())
    importers = tuple(
        sorted({span for _, item in matches for span in item.importers}, key=lambda s: s.sort_key)
    )
    confidence = max(c for c, _ in matches)
    if symbols and syntax is not None:
        paths = {span.path for span in importers}
        for file in syntax.files:
            if file.path not in paths:
                continue
            for ref in file.imports:
                if specifier_match(package.ecosystem, package.name, ref.specifier) is None:
                    continue
                if symbols & set(ref.names) or symbols & set(file.type_refs):
                    return Reach("symbol_reached", CONFIDENCE_SYMBOL, importers[:MAX_IMPORTERS])
    return Reach("imported", confidence, importers[:MAX_IMPORTERS])


def next_fix(vuln: Vulnerability) -> str | None:
    """Smallest fixed version above the installed one (advisories list one fix per release line)."""
    current = version_key(vuln.version or "0")
    return next((f for f in vuln.fixed_versions if version_key(f) > current), None)


def priority(cvss: float | None, band: Severity, epss: float | None, kev: bool, stage: str) -> float:
    norm = (cvss if cvss is not None else BAND_SCORE.get(band, 5.5)) / 10.0
    value = norm * (0.5 + 0.5 * (epss or 0.0)) * (1.5 if kev else 1.0) * REACH_FACTOR[stage]
    return round(value, 6)


@register_step
class SecurityDeps(SecurityStep):
    id = "analyze.security.deps"
    stage = Stage.ANALYZE
    scope = Scope.HEAD
    requires = ("deps.inventory",)
    optional_requires = ("deps.manifests", "deps.external_usage", "syntax.files")
    provides = ("security.vulns", "metrics/analyze.security.deps", "findings/analyze.security.deps")
    optional = True
    Params = DepsParams

    def run(self, ctx: StepContext, params: StepParams) -> StepResult:
        assert isinstance(params, DepsParams)
        inventory = ctx.inputs.get("deps.inventory", DependencyInventory)
        manifests = ctx.inputs.maybe("deps.manifests", ManifestIndex)
        usage = ctx.inputs.maybe("deps.external_usage", ExternalUsage)
        syntax = ctx.inputs.maybe("syntax.files", SyntaxIndex)
        notes: list[str] = []
        own = {m.published_name for m in (manifests.manifests if manifests else ()) if m.published_name}
        candidates: dict[tuple[str, str, str], list[Package]] = defaultdict(list)
        unversioned: set[str] = set()
        for package in inventory.packages:
            if package.ecosystem not in OSV_ECOSYSTEM or self._private(package, own, params.private_packages):
                continue
            version = (package.version or "").strip()
            if not EXACT_VERSION.fullmatch(version):
                unversioned.add(f"{package.ecosystem}:{package.name}")
                continue
            candidates[(package.ecosystem, package.name, version)].append(package)
        notes.extend(self._lockfile_notes(inventory, manifests))
        if unversioned:
            notes.append(
                f"{len(unversioned)} Abhängigkeiten ohne exakte Version (kein Lockfile?) nicht geprüft"
            )
        if usage is None:
            notes.append("Keine Importdaten (deps.external_usage): Erreichbarkeit nur 'declared'")
        snapshots: list[DataSnapshot] = []
        query = OsvQuery(
            packages=tuple(
                OsvPackage(ecosystem=OSV_ECOSYSTEM[eco], name=name, version=version)
                for eco, name, version in sorted(candidates)
            )
        )
        osv: dict[str, Any] | None = None
        if query.packages:
            try:
                snapshot = ctx.data.get("osv", query)
                osv = json.loads(snapshot.content)
                snapshots.append(snapshot)
            except (DataUnavailable, ValueError) as exc:
                notes.append(f"OSV nicht verfügbar ({type(exc).__name__}): keine Schwachstellendaten")
        if osv and osv.get("truncated"):
            notes.append("OSV-Antwort gekürzt (Seitenumbruch bzw. mehr als 400 Advisories)")
        advisories = self._advisories(osv, candidates) if osv else []
        cves = tuple(sorted({cve for _, advisory in advisories for cve in advisory.cves}))
        epss = self._lookup(ctx, "epss", cves, snapshots, notes)
        kev = self._lookup(ctx, "kev", cves, snapshots, notes)
        epss_scores: dict[str, float] = epss.get("scores", {}) if epss else {}
        kev_listed = set(kev.get("kev", [])) if kev else set()

        vulns: list[Vulnerability] = []
        for package, advisory in advisories:
            cvss = advisory.cvss()
            band = severity_band(cvss, advisory.label())
            epss_value = max((epss_scores[c] for c in advisory.cves if c in epss_scores), default=None)
            in_kev = any(c in kev_listed for c in advisory.cves)
            reach = reachability(package, advisory.symbols(package.ecosystem, package.name), usage, syntax)
            manifest = (
                ctx.span(
                    package.manifest_path,
                    LineSpan(start_line=package.manifest_line, end_line=package.manifest_line),
                )
                if package.manifest_path and package.manifest_line
                else None
            )
            vulns.append(
                Vulnerability(
                    osv_id=advisory.osv_id,
                    aliases=advisory.aliases,
                    ecosystem=package.ecosystem,
                    package=package.name,
                    version=package.version,
                    fixed_versions=advisory.fixed(package.ecosystem, package.name),
                    cvss=cvss,
                    severity=band,
                    epss=epss_value,
                    kev=in_kev,
                    reachability=reach.stage,
                    reachability_confidence=reach.confidence,
                    manifest=manifest,
                    importers=reach.importers,
                    priority=priority(cvss, band, epss_value, in_kev, reach.stage),
                )
            )
        vulns.sort(key=lambda v: (-v.priority, v.osv_id, v.ecosystem, v.package, v.version or ""))
        table = VulnTable(
            vulnerabilities=tuple(vulns),
            data_snapshots=tuple(sorted(s.id for s in snapshots)),
            coverage_notes=tuple(notes),
        )
        known = osv is not None or not query.packages
        repo = repo_id()
        metrics = self.metrics(
            {
                ("vuln_count", repo): len(vulns) if known else None,
                ("vuln_reachable_count", repo): sum(v.reachability != "declared" for v in vulns)
                if known
                else None,
                ("vuln_kev_count", repo): sum(v.kev for v in vulns) if known and kev is not None else None,
                ("vuln_priority_max", repo): max((v.priority for v in vulns), default=0.0) if known else None,
            }
        )
        coverage = self.note("; ".join(notes)) if notes else None
        return StepResult(
            artifacts={"security.vulns": table},
            metrics=metrics,
            findings=self._findings(ctx, vulns),
            coverage=coverage,
        )

    @staticmethod
    def _private(package: Package, own: set[str], private: frozenset[str]) -> bool:
        if package.name in own:
            return True
        key = f"{package.ecosystem}:{package.name}"
        if key in private:
            return True
        if package.ecosystem in ("maven", "gradle"):
            group = package.name.split(":", 1)[0]
            prefixes = {p.split(":", 1)[0] for p in own} | {
                p.split(":", 1)[1] for p in private if p.startswith(("maven:", "gradle:"))
            }
            return any(group == p or group.startswith(p + ".") for p in prefixes if p)
        return False

    @staticmethod
    def _lockfile_notes(inventory: DependencyInventory, manifests: ManifestIndex | None) -> list[str]:
        notes = []
        ecosystems = {p.ecosystem for p in inventory.packages if p.ecosystem in OSV_ECOSYSTEM}
        transitive = {p.ecosystem for p in inventory.packages if p.direct is not True}
        for eco in sorted(ecosystems - transitive):
            notes.append(f"{eco}: keine transitiven Abhängigkeiten im Inventar (kein Lockfile erkannt)")
        kinds = {m.ecosystem for m in manifests.manifests} if manifests else set()
        if "gradle" in kinds and "maven" not in kinds:
            notes.append(
                "Gradle-only: Versionen nur aus statisch lesbaren Deklarationen, kein aufgelöster Graph"
            )
        return notes

    @staticmethod
    def _advisories(
        osv: dict[str, Any], candidates: dict[tuple[str, str, str], list[Package]]
    ) -> list[tuple[Package, Advisory]]:
        by_osv = {
            (OSV_ECOSYSTEM[eco], name, version): packages
            for (eco, name, version), packages in candidates.items()
        }
        records = osv.get("vulns", {})
        result: list[tuple[Package, Advisory]] = []
        for row in osv.get("results", []):
            packages = by_osv.get((row.get("ecosystem"), row.get("name"), row.get("version")))
            if not packages:
                continue
            package = min(
                packages, key=lambda p: (p.direct is not True, p.manifest_path or "~", p.manifest_line or 0)
            )
            result.extend((package, advisory) for advisory in group_advisories(row.get("ids", []), records))
        return result

    @staticmethod
    def _lookup(
        ctx: StepContext, source: str, cves: tuple[str, ...], snapshots: list[DataSnapshot], notes: list[str]
    ) -> dict[str, Any] | None:
        if not cves:
            return None
        try:
            snapshot = ctx.data.get(source, CveQuery(cves=cves))
            snapshots.append(snapshot)
            data: dict[str, Any] = json.loads(snapshot.content)
            return data
        except (DataUnavailable, ValueError) as exc:
            notes.append(f"{source.upper()} nicht verfügbar ({type(exc).__name__})")
            return None

    def _findings(self, ctx: StepContext, vulns: list[Vulnerability]) -> tuple[Finding, ...]:
        builder = ctx.findings.for_step(self)
        by_package: dict[tuple[str, str], list[Vulnerability]] = defaultdict(list)
        for vuln in vulns:
            by_package[(vuln.ecosystem, vuln.package)].append(vuln)
        for (ecosystem, name), items in sorted(by_package.items()):
            reachable = [v for v in items if v.reachability != "declared"]
            rule = "SEC-001" if reachable else "SEC-002"
            relevant = reachable or items
            worst = max(relevant, key=lambda v: (v.severity.rank, v.priority))
            stage = max(relevant, key=lambda v: REACH_FACTOR[v.reachability]).reachability
            cvss_values = [v.cvss for v in items if v.cvss is not None]
            epss_values = [v.epss for v in items if v.epss is not None]
            fixes = sorted(filter(None, (next_fix(v) for v in items)), key=version_key)
            ids = sorted({v.osv_id for v in items})
            dep = dependency_id(ecosystem, name)
            spans = [v.manifest for v in items if v.manifest is not None] + [
                s for v in items for s in v.importers
            ]
            if not spans:
                continue  # no traceable location (package without manifest line) – stays in security.vulns
            builder.add(
                rule_id=rule,
                entities=(dep, *(file_id(s.path) for s in spans)),
                anchor=dependency_anchor(ecosystem, name, ",".join(ids)),
                occurrences=spans[: MAX_IMPORTERS + 1],
                confidence=max(v.reachability_confidence for v in relevant),
                facts=(
                    self.fact(
                        "vuln_priority",
                        dep,
                        max(v.priority for v in items),
                        f"Priorität {max(v.priority for v in items):.2f}",
                    ),
                    self.fact(
                        "advisory_count", dep, len(ids), f"{len(ids)} Advisories: {', '.join(ids[:5])}"
                    ),
                    *(
                        (self.fact("cvss_max", dep, max(cvss_values), f"CVSS {max(cvss_values):.1f}"),)
                        if cvss_values
                        else ()
                    ),
                    *(
                        (self.fact("epss_max", dep, max(epss_values), f"EPSS {max(epss_values):.1%}"),)
                        if epss_values
                        else ()
                    ),
                ),
                template_vars={
                    "package": name,
                    "ecosystem": ecosystem,
                    "version": worst.version or "?",
                    "n": len(ids),
                    "ids": ", ".join(ids[:3]),
                    "band": worst.severity.value,
                    "cvss": max(cvss_values) if cvss_values else None,
                    "epss": max(epss_values) if epss_values else None,
                    "kev": any(v.kev for v in items),
                    "reach": stage,
                    "fixed": fixes[-1] if fixes else None,
                },
                tags=("dependency", stage),
            )
        return builder.build()
