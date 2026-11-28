import { AlertTriangle, Info } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { useAnalysisCtx } from "../../app/analysis-context";
import type { Schemas } from "../../lib/api";
import { cn } from "../../lib/cn";
import { formatNumber, formatPercent } from "../../lib/format";
import { useView } from "../../lib/queries";
import { useDrawerState } from "../../lib/url-state";
import { Badge, Card, CardHeader, DataTable, ErrorState, LoadingState, PageHeader, SeverityIcon, type Column } from "../../ui";

type Complexity = Schemas["QualityComplexityView"];
type Lint = Schemas["QualityLintView"];
type Tests = Schemas["QualityTestsView"];
type Care = Schemas["CareView"];
type EntityRow = Schemas["EntityRow"];

const BUCKET_CLASS = ["bg-success-text", "bg-warning-text", "bg-severity-high", "bg-severity-critical"];

/** `/quality` (FE-05): risk profiles, complexity, duplication, lint, coding standard and tests (never "Coverage" without data). */
export default function QualityPage() {
  const { t } = useTranslation("quality");
  const ctx = useAnalysisCtx();
  const complexity = useView<Complexity>(ctx.analysisId, "view.quality.complexity", { retry: false });
  const lint = useView<Lint>(ctx.analysisId, "view.quality.lint", { retry: false });
  const tests = useView<Tests>(ctx.analysisId, "view.quality.tests", { retry: false });
  const care = useView<Care>(ctx.analysisId, "view.care", { retry: false });

  if (complexity.isLoading || lint.isLoading || tests.isLoading) return <LoadingState rows={4} />;
  const firstError = complexity.error ?? lint.error ?? tests.error;
  if (firstError && !complexity.data && !lint.data && !tests.data) return <ErrorState error={firstError} />;

  return (
    <div className="space-y-4">
      <PageHeader title={t("title")} subtitle={t("subtitle")} />
      {complexity.data ? <ComplexitySection data={complexity.data} /> : null}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        {lint.data ? <LintSection data={lint.data} /> : null}
        <StandardSection lint={lint.data} care={care.data} />
      </div>
      {tests.data ? <TestsSection data={tests.data} /> : null}
    </div>
  );
}

function Kpi({ label, value, hint }: { label: string; value: string; hint?: ReactNode }) {
  return (
    <div className="rounded-md bg-surface-subtle p-3">
      <dt className="text-caption text-fg-secondary">{label}</dt>
      <dd className="text-kpi text-fg tabular-nums">{value}</dd>
      {hint ? <p className="mt-1 text-caption text-fg-secondary">{hint}</p> : null}
    </div>
  );
}

function ComplexitySection({ data }: { data: Complexity }) {
  const { t } = useTranslation("quality");
  const drawer = useDrawerState();
  const metricKeys = [...new Set(data.worstFunctions.flatMap((f) => Object.keys(f.values ?? {})))];
  const columns: Column<EntityRow>[] = [
    {
      key: "fn",
      header: t("complexity.function"),
      render: (r) => (
        <span className="font-mono text-small" title={r.entityId}>
          {r.label}
        </span>
      ),
      sortValue: (r) => r.label,
    },
    ...metricKeys.map((k) => ({ key: k, header: t(`metric.${k}`, { defaultValue: k }), render: (r: EntityRow) => formatNumber(r.values?.[k] ?? null), sortValue: (r: EntityRow) => r.values?.[k] ?? -1, align: "right" as const })),
  ];
  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
      <Card className="xl:col-span-2">
        <CardHeader title={t("profile.title")} subtitle={t("profile.subtitle")} />
        {data.profiles.length ? (
          <ul className="space-y-3" aria-label={t("profile.title")}>
            {data.profiles.map((p) => (
              <li key={`${p.entityId}-${p.metricId}`}>
                <div className="mb-1 flex items-center justify-between text-small">
                  <button type="button" onClick={() => drawer.openEntity(p.entityId)} className="text-link hover:underline">
                    {p.entityId === "repo:" ? t("profile.repo") : p.entityId.replace(/^[a-z]+:/, "")}
                  </button>
                  <span className="text-caption text-fg-secondary">
                    {t(`metric.${p.metricId}`, { defaultValue: p.metricId })}
                    {p.isSurrogate ? ` · ${t("profile.surrogate")}` : ""}
                  </span>
                </div>
                <div className="flex h-5 w-full overflow-hidden rounded-xs" role="img" aria-label={p.buckets.map((b) => `${b.label}: ${formatPercent(b.share)}`).join(", ")}>
                  {p.buckets.map((b, i) => (
                    <div key={b.label} className={cn(BUCKET_CLASS[i] ?? "bg-fg-secondary")} style={{ width: `${b.share * 100}%` }} title={`${b.label}: ${formatPercent(b.share)} (${b.codeLines} LOC)`} />
                  ))}
                </div>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-small text-fg-secondary">{t("none")}</p>
        )}
        {data.profiles[0] ? (
          <ul className="mt-3 flex flex-wrap gap-3 text-caption text-fg-secondary">
            {data.profiles[0].buckets.map((b, i) => (
              <li key={b.label} className="inline-flex items-center gap-1">
                <span aria-hidden className={cn("size-3 rounded-xs", BUCKET_CLASS[i])} />
                {t(`profile.bucket.${i}`, { range: b.label })}
              </li>
            ))}
          </ul>
        ) : null}
      </Card>
      <Card>
        <CardHeader title={t("duplication.title")} />
        <dl className="grid grid-cols-2 gap-2">
          <Kpi label={t("duplication.lines")} value={formatPercent(data.duplicatedLineShare, 1)} />
          <Kpi label={t("duplication.near")} value={formatPercent(data.nearDuplicateRate, 1)} />
        </dl>
        {data.cloneFingerprints.length ? (
          <ul className="mt-3 space-y-1">
            {data.cloneFingerprints.map((fp, i) => (
              <li key={fp}>
                <button type="button" onClick={() => drawer.openFinding(fp)} className="text-small text-link hover:underline">
                  {t("duplication.clone", { n: i + 1 })}
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p className="mt-3 text-small text-fg-secondary">{t("duplication.none")}</p>
        )}
      </Card>
      <Card className="xl:col-span-3">
        <CardHeader title={t("complexity.title")} subtitle={t("complexity.subtitle")} />
        {data.worstFunctions.length ? (
          <DataTable rows={data.worstFunctions} columns={columns} rowKey={(r) => r.entityId} caption={t("complexity.title")} onRowClick={(r) => drawer.openEntity(r.entityId)} />
        ) : (
          <p className="text-small text-fg-secondary">{t("none")}</p>
        )}
      </Card>
    </div>
  );
}

function LintSection({ data }: { data: Lint }) {
  const { t } = useTranslation("quality");
  const drawer = useDrawerState();
  const density = Object.entries(data.densityPerKloc ?? {}).sort((a, b) => b[1] - a[1]);
  const maxDensity = Math.max(1e-9, ...density.map(([, v]) => v));
  const skipped = Object.entries(data.toolsNotApplicable ?? {});
  return (
    <Card>
      <CardHeader title={t("lint.title")} subtitle={t(`lint.mode.${data.mode}`)} />
      {density.length ? (
        <ul className="mb-4 space-y-1.5" aria-label={t("lint.density")}>
          {density.slice(0, 12).map(([module, v]) => (
            <li key={module} className="grid grid-cols-[8rem_1fr_3.5rem] items-center gap-2 text-small">
              <span className="truncate text-fg" title={module}>
                {module.replace(/^module:/, "")}
              </span>
              <span className="h-2 rounded-full bg-track">
                <span className="block h-2 rounded-full bg-severity-medium" style={{ width: `${(v / maxDensity) * 100}%` }} />
              </span>
              <span className="text-right text-caption tabular-nums text-fg-secondary">{formatNumber(v, 1)}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="mb-3 text-small text-fg-secondary">{t("lint.noDensity")}</p>
      )}
      {data.topRules.length ? (
        <table className="w-full text-small">
          <thead>
            <tr className="text-left text-caption text-fg-secondary">
              <th className="font-normal">{t("lint.rule")}</th>
              <th className="font-normal">{t("lint.tool")}</th>
              <th className="text-right font-normal">{t("lint.count")}</th>
            </tr>
          </thead>
          <tbody>
            {data.topRules.map((r) => (
              <tr key={`${r.tool}:${r.rule}`} className="border-t border-border">
                <td className="py-1">
                  <span className="inline-flex items-center gap-1">
                    <SeverityIcon severity={r.severity} />
                    <code className="font-mono">{r.rule}</code>
                  </span>
                </td>
                <td>{r.tool}</td>
                <td className="text-right tabular-nums">{r.count}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
      {data.curatedRuleFingerprints.length ? (
        <div className="mt-3">
          <p className="text-caption text-fg-secondary">{t("lint.curated")}</p>
          <div className="mt-1 flex flex-wrap gap-2">
            {data.curatedRuleFingerprints.map((fp, i) => (
              <button key={fp} type="button" onClick={() => drawer.openFinding(fp)} className="text-small text-link hover:underline">
                {t("lint.curatedLink", { n: i + 1 })}
              </button>
            ))}
          </div>
        </div>
      ) : null}
      {skipped.length ? (
        <p className="mt-3 text-caption text-fg-secondary">
          {t("lint.skipped")} {skipped.map(([tool, why]) => `${tool} (${why})`).join(", ")}
        </p>
      ) : null}
    </Card>
  );
}

function StandardSection({ lint, care }: { lint: Lint | undefined; care: Care | undefined }) {
  const { t } = useTranslation("quality");
  const drawer = useDrawerState();
  return (
    <Card>
      <CardHeader title={t("standard.title")} subtitle={t("standard.subtitle")} />
      <dl className="grid grid-cols-2 gap-2">
        <Kpi label={t("standard.consistency")} value={formatPercent(care?.styleConsistency ?? null)} />
        <Kpi label={t("standard.entropy")} value={formatNumber(lint?.conventionEntropy ?? null, 2)} hint={t("standard.entropyHint")} />
      </dl>
      <p className="mt-3 text-small text-fg">
        <span className="text-fg-secondary">{t("standard.declared")} </span>
        {lint?.declaredStandards.length ? lint.declaredStandards.map((s) => <Badge key={s} className="mr-1">{s}</Badge>) : t("standard.noneDeclared")}
      </p>
      {care?.deviations.length ? (
        <ul className="mt-3 space-y-1 text-small">
          {care.deviations.slice(0, 10).map((d) => (
            <li key={d.path} className="flex gap-2">
              <AlertTriangle aria-hidden className="mt-0.5 size-4 shrink-0 text-warning-text" />
              <span className="min-w-0">
                <button type="button" onClick={() => drawer.openEntity(`file:${d.path}`)} className="font-mono text-caption text-link hover:underline">
                  {d.path}
                </button>{" "}
                <span className="text-fg-secondary">
                  {formatPercent(d.deviationShare)} · {d.reasons.join(", ")}
                </span>
              </span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-3 text-small text-fg-secondary">{t("standard.noDeviations")}</p>
      )}
    </Card>
  );
}

function TestsSection({ data }: { data: Tests }) {
  const { t } = useTranslation("quality");
  const drawer = useDrawerState();
  const metricKeys = [...new Set(data.modules.flatMap((m) => Object.keys(m.values ?? {})))];
  return (
    <Card>
      <CardHeader title={t("tests.title")} />
      <dl className="grid grid-cols-2 gap-2 md:grid-cols-4">
        <Kpi label={t("tests.ratio")} value={formatPercent(data.testRatio, 1)} hint={t("tests.ratioHint")} />
        <Kpi label={t("tests.coevolution")} value={formatPercent(data.coevolution)} hint={t("tests.coevolutionHint")} />
        <Kpi label={t("tests.staticRef")} value={formatPercent(data.staticReferenceShare)} hint={t("tests.staticRefHint")} />
        {data.importedCoverageLineRate !== null && data.importedCoverageSource ? (
          <Kpi label={t("tests.coverage")} value={formatPercent(data.importedCoverageLineRate)} hint={t("tests.coverageSource", { source: data.importedCoverageSource })} />
        ) : (
          <Kpi label={t("tests.coverage")} value="–" hint={t("tests.noCoverage")} />
        )}
      </dl>
      <p className="mt-3 flex items-start gap-2 rounded-md bg-info-bg p-2 text-small text-info-text">
        <Info aria-hidden className="mt-0.5 size-4 shrink-0" />
        {data.noCoverageNote}
      </p>
      {data.modules.length ? (
        <table className="mt-3 w-full text-small">
          <thead>
            <tr className="text-left text-caption text-fg-secondary">
              <th className="font-normal">{t("tests.module")}</th>
              {metricKeys.map((k) => (
                <th key={k} className="text-right font-normal">
                  {t(`metric.${k}`, { defaultValue: k })}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.modules.map((m) => (
              <tr key={m.entityId} className="border-t border-border">
                <td className="py-1">
                  <button type="button" onClick={() => drawer.openEntity(m.entityId)} className="text-link hover:underline">
                    {m.label}
                  </button>
                </td>
                {metricKeys.map((k) => (
                  <td key={k} className="text-right tabular-nums">
                    {formatNumber(m.values?.[k] ?? null, 2)}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      ) : null}
    </Card>
  );
}
