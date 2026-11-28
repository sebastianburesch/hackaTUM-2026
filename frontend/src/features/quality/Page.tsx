/**
 * Quality & Testing (FE-05): duplication with the clone list, lint findings grouped by severity, style consistency,
 * rework and cross-module commits, test referencing per module and dead-code candidates (code on click).
 */
import { useState } from "react";

import { useAnalysisCtx } from "../../app/analysis-context";
import { AnalysisCodeDrawer } from "../../app/code-drawer";
import type { Schemas, Severity } from "../../lib/api";
import { cn } from "../../lib/cn";
import { formatNumber, formatPercent } from "../../lib/format";
import { useView } from "../../lib/queries";
import { Badge, Button, Card, CardHeader, ErrorState, LoadingState, PageHeader, SeverityIcon, ui, type CodeTarget } from "../../ui";

type Complexity = Schemas["QualityComplexityView"];
type Clone = Schemas["CloneView"];
type Lint = Schemas["QualityLintView"];
type Tests = Schemas["QualityTestsView"];
type Maintenance = Schemas["QualityMaintenanceView"];
type DeadCode = Schemas["DeadCodeCandidate"];
type OpenCode = (target: CodeTarget) => void;

const SEVERITY_ORDER: Severity[] = ["critical", "high", "medium", "low", "info"];
const SEVERITY_BAR: Record<Severity, string> = {
  critical: "bg-severity-critical",
  high: "bg-severity-high",
  medium: "bg-severity-medium",
  low: "bg-severity-low",
  info: "bg-fg-secondary",
};
const PAGE = 8;

export default function QualityPage() {
  const ctx = useAnalysisCtx();
  const complexity = useView<Complexity>(ctx.analysisId, "view.quality.complexity", { retry: false });
  const lint = useView<Lint>(ctx.analysisId, "view.quality.lint", { retry: false });
  const tests = useView<Tests>(ctx.analysisId, "view.quality.tests", { retry: false });
  const maintenance = useView<Maintenance>(ctx.analysisId, "view.quality.maintenance", { retry: false });
  const [code, setCode] = useState<CodeTarget | null>(null);

  if (complexity.isLoading || lint.isLoading || tests.isLoading || maintenance.isLoading) return <LoadingState rows={4} />;
  const firstError = complexity.error ?? lint.error ?? tests.error;
  if (firstError && !complexity.data && !lint.data && !tests.data) return <ErrorState error={firstError} />;

  return (
    <div className="space-y-4">
      <PageHeader title="Quality & Testing" subtitle="Duplication, lint, coding standard, change behaviour and tests of the analysed commit" />
      {complexity.data ? <DuplicationSection data={complexity.data} openCode={setCode} /> : null}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        {lint.data ? <LintSection data={lint.data} /> : null}
        <div className="space-y-4">
          <Card>
            <CardHeader title="Coding standard" />
            <Kpi label="Style consistency" value={formatPercent(lint.data?.styleConsistency ?? null)} hint="Share of files that follow the dominant formatting conventions of the repository" />
          </Card>
          <Card>
            <CardHeader title="Change behaviour" />
            <div className="space-y-2">
              <Kpi label="Rework rate" value={formatPercent(maintenance.data?.reworkRate ?? null)} hint="Share of changed lines that rewrite recently written code" />
              <Kpi label="Cross-module commits" value={formatPercent(maintenance.data?.crossModuleCommitShare ?? null)} hint="Share of commits that touch more than one module at once" />
            </div>
          </Card>
        </div>
      </div>
      {tests.data ? <TestsSection data={tests.data} /> : null}
      {maintenance.data ? <DeadCodeSection items={maintenance.data.deadCode} openCode={setCode} /> : null}
      <AnalysisCodeDrawer target={code} onClose={() => setCode(null)} />
    </div>
  );
}

function Kpi({ label, value, hint, large }: { label: string; value: string; hint?: string; large?: boolean }) {
  return (
    <div className="rounded-md bg-surface-subtle p-3">
      <p className="text-caption text-fg-secondary">{label}</p>
      <p className={cn("tabular-nums text-fg", large ? "text-display" : "text-kpi")}>{value}</p>
      {hint ? <p className="mt-1 text-caption text-fg-secondary">{hint}</p> : null}
    </div>
  );
}

function usePaged<T>(items: T[], size = PAGE) {
  const [page, setPage] = useState(0);
  const pages = Math.max(1, Math.ceil(items.length / size));
  const current = Math.min(page, pages - 1);
  return { visible: items.slice(current * size, (current + 1) * size), pager: <ui.Pagination page={current} pages={pages} onPage={setPage} /> };
}

const spanLabel = (s: Clone["instances"][number]) => `${s.path}:${s.startLine}–${s.endLine}`;

function DuplicationSection({ data, openCode }: { data: Complexity; openCode: OpenCode }) {
  const clones = [...data.clones].sort((a, b) => b.lines * b.instances.length - a.lines * a.instances.length);
  const { visible, pager } = usePaged(clones);
  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
      <Card>
        <CardHeader title="Duplication" />
        <Kpi large label="Duplicated lines" value={formatPercent(data.duplicatedLineShare, 1)} hint="Share of code lines that occur more than once (copy & paste clones)" />
        <p className="mt-3 text-small text-fg-secondary">{formatNumber(data.cloneCount)} clone groups found</p>
      </Card>
      <Card className="xl:col-span-2">
        <CardHeader title={`Clones (${clones.length})`} subtitle="Largest first – click a location to see the code" />
        {clones.length ? (
          <div className="space-y-2">
            <ul className="divide-y divide-border">
              {visible.map((c) => (
                <li key={c.id} className="py-2">
                  <p className="mb-1 text-small font-semibold text-fg">
                    {c.lines} lines × {c.instances.length} copies
                    {c.tokens ? <span className="ml-2 text-caption font-normal text-fg-secondary">{formatNumber(c.tokens)} tokens</span> : null}
                  </p>
                  <ul className="flex flex-wrap gap-x-4 gap-y-1">
                    {c.instances.map((s) => (
                      <li key={spanLabel(s)}>
                        <button type="button" onClick={() => openCode({ path: s.path, repo: s.repo, start: s.startLine, end: s.endLine })} className="font-mono text-caption text-link hover:underline">
                          {spanLabel(s)}
                        </button>
                      </li>
                    ))}
                  </ul>
                </li>
              ))}
            </ul>
            {pager}
          </div>
        ) : (
          <p className="text-small text-fg-secondary">No clones found.</p>
        )}
      </Card>
    </div>
  );
}

const capitalise = (s: string) => `${s.charAt(0).toUpperCase()}${s.slice(1)}`;

function LintSection({ data }: { data: Lint }) {
  const present = SEVERITY_ORDER.filter((s) => data.rules.some((r) => r.severity === s));
  const [choice, setChoice] = useState<Severity | null>(null);
  const severity = choice && present.includes(choice) ? choice : (present[0] ?? "medium");
  const rules = data.rules.filter((r) => r.severity === severity).sort((a, b) => b.count - a.count);
  const { visible, pager } = usePaged(rules, 10);
  const density = SEVERITY_ORDER.map((s) => [s, data.densityPerKloc?.[s] ?? 0] as const).filter(([, v]) => v > 0);
  const max = Math.max(1e-9, ...density.map(([, v]) => v));
  const skipped = Object.entries(data.toolsNotApplicable ?? {});
  return (
    <Card className="xl:col-span-2">
      <CardHeader
        title="Lint"
        subtitle={data.mode === "baseline" ? "Checked with a neutral baseline rule set (the repository has no lint configuration of its own)" : "Checked with the lint configuration of the repository"}
      />
      <div className="mb-4 grid grid-cols-1 gap-4 md:grid-cols-[14rem_1fr]">
        <Kpi
          label="Lint density"
          value={data.lintDensityPerKloc === null || data.lintDensityPerKloc === undefined ? "–" : formatNumber(data.lintDensityPerKloc, 1)}
          hint="Lint hits per 1,000 lines of code; the bars split it by severity"
        />
        {density.length ? (
          <ul className="space-y-1.5 self-center" aria-label="Lint density by severity">
            {density.map(([s, v]) => (
              <li key={s} className="grid grid-cols-[6rem_1fr_3.5rem] items-center gap-2 text-small">
                <SeverityIcon severity={s} withLabel />
                <span className="h-2 rounded-full bg-track">
                  <span className={cn("block h-2 rounded-full", SEVERITY_BAR[s])} style={{ width: `${(v / max) * 100}%` }} />
                </span>
                <span className="text-right text-caption tabular-nums text-fg-secondary">{formatNumber(v, 1)}</span>
              </li>
            ))}
          </ul>
        ) : (
          <p className="self-center text-small text-fg-secondary">No lint hits.</p>
        )}
      </div>
      {present.length ? (
        <div className="space-y-2">
          <div className="flex items-center justify-between gap-2">
            <p className="text-small font-semibold text-fg">Rules</p>
            <ui.Select
              label="Severity"
              value={severity}
              onValueChange={(v) => setChoice(v as Severity)}
              options={present.map((s) => ({ value: s, label: `${capitalise(s)} (${data.rules.filter((r) => r.severity === s).length})` }))}
            />
          </div>
          <ui.Table>
            <ui.TableHeader>
              <ui.TableRow>
                <ui.TableHead>Rule</ui.TableHead>
                <ui.TableHead>Tool</ui.TableHead>
                <ui.TableHead className="text-right">Hits</ui.TableHead>
              </ui.TableRow>
            </ui.TableHeader>
            <ui.TableBody>
              {visible.map((r) => (
                <ui.TableRow key={`${r.tool}:${r.rule}`}>
                  <ui.TableCell>
                    <code className="font-mono text-small">{r.rule}</code>
                  </ui.TableCell>
                  <ui.TableCell>{r.tool}</ui.TableCell>
                  <ui.TableCell className="text-right tabular-nums">{formatNumber(r.count)}</ui.TableCell>
                </ui.TableRow>
              ))}
            </ui.TableBody>
          </ui.Table>
          {pager}
        </div>
      ) : null}
      {skipped.length ? <p className="mt-3 text-caption text-fg-secondary">Not run: {skipped.map(([tool, why]) => `${tool} (${why})`).join(", ")}</p> : null}
    </Card>
  );
}

function TestsSection({ data }: { data: Tests }) {
  const [all, setAll] = useState(false);
  const rows = data.modules
    .map((m) => ({
      id: m.entityId,
      label: m.label,
      share: m.values?.static_reference_share ?? null,
      ratio: m.values?.test_ratio ?? null,
      lines: m.values?.production_lines ?? 0,
    }))
    .filter((m) => m.lines > 0)
    .sort((a, b) => (a.share ?? -1) - (b.share ?? -1) || b.lines - a.lines);
  const shown = all ? rows : rows.slice(0, 15);
  return (
    <Card>
      <CardHeader title="Tests" subtitle="Static analysis of the test code – this is not a runtime coverage measurement" />
      <div className="grid grid-cols-1 gap-2 md:grid-cols-3">
        <Kpi label="Test code ratio" value={formatPercent(data.testRatio, 1)} hint="Lines of test code per line of production code" />
        <Kpi label="Code changes with test changes" value={formatPercent(data.coevolution)} hint="Share of commits changing production code that also changed tests" />
        <Kpi label="Code referenced by tests" value={formatPercent(data.staticReferenceShare)} hint="Share of production files that a test file imports or calls" />
      </div>
      {rows.length ? (
        <div className="mt-4 space-y-2">
          <p className="text-small font-semibold text-fg">Code referenced by tests, per module (least tested first)</p>
          <ul className="space-y-1.5" aria-label="Code referenced by tests per module">
            {shown.map((m) => (
              <li
                key={m.id}
                className="grid grid-cols-[minmax(6rem,14rem)_1fr_3.5rem] items-center gap-2 text-small"
                title={`${m.label}: ${formatPercent(m.share)} referenced · test ratio ${formatPercent(m.ratio, 1)} · ${formatNumber(m.lines)} lines`}
              >
                <span className="truncate text-fg">{m.label}</span>
                <span className="h-3 rounded-sm bg-track">
                  <span
                    className={cn("block h-3 rounded-sm", (m.share ?? 0) < 0.3 ? "bg-severity-high" : (m.share ?? 0) < 0.6 ? "bg-severity-medium" : "bg-success-text")}
                    style={{ width: `${Math.max(1, (m.share ?? 0) * 100)}%` }}
                  />
                </span>
                <span className="text-right text-caption tabular-nums text-fg-secondary">{formatPercent(m.share)}</span>
              </li>
            ))}
          </ul>
          {rows.length > 15 ? (
            <Button size="sm" variant="ghost" onClick={() => setAll(!all)}>
              {all ? "Show fewer" : `Show all ${rows.length} modules`}
            </Button>
          ) : null}
        </div>
      ) : null}
    </Card>
  );
}

function DeadCodeSection({ items, openCode }: { items: DeadCode[]; openCode: OpenCode }) {
  const { visible, pager } = usePaged(items);
  return (
    <Card>
      <CardHeader title={`Dead-code candidates (${items.length})`} subtitle="Files nothing seems to use – please verify before deleting. Click a candidate to see its code." />
      {items.length ? (
        <div className="space-y-2">
          <ul className="divide-y divide-border">
            {visible.map((d) => (
              <li key={d.fingerprint}>
                <button
                  type="button"
                  disabled={!d.span}
                  onClick={() => d.span && openCode({ path: d.span.path, repo: d.span.repo, title: d.name })}
                  className="flex w-full items-center gap-3 py-2 text-left hover:bg-surface-subtle"
                >
                  <span className="min-w-0 flex-1">
                    <span className="block truncate font-mono text-small text-link">{d.span?.path ?? d.name}</span>
                    <span className="block text-caption text-fg-secondary">{d.reason}</span>
                  </span>
                  {d.module ? <Badge>{d.module.replace(/^module:/, "")}</Badge> : null}
                  {d.lines ? <span className="text-caption tabular-nums text-fg-secondary">{formatNumber(d.lines)} lines</span> : null}
                  <Badge tone={d.confidence >= 0.7 ? "warning" : "neutral"}>{formatPercent(d.confidence)} confidence</Badge>
                </button>
              </li>
            ))}
          </ul>
          {pager}
        </div>
      ) : (
        <p className="text-small text-fg-secondary">No dead-code candidates.</p>
      )}
    </Card>
  );
}
