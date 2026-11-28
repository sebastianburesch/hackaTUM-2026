import type { EChartsOption } from "echarts";
import { FlaskConical } from "lucide-react";
import { useMemo } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { useAnalysisCtx } from "../../app/analysis-context";
import type { Grade, Schemas } from "../../lib/api";
import { formatNumber } from "../../lib/format";
import { useView } from "../../lib/queries";
import { useDrawerState } from "../../lib/url-state";
import { Button, Card, CardHeader, ChartFrame, EffortChip, EmptyState, ErrorState, GradeBadge, ImpactChip, LoadingState, PageHeader } from "../../ui";

type Plan = Schemas["PlanView"];
type Measure = Schemas["Measure"];

const EFFORT_POINTS = { S: 1, M: 3, L: 8 } as const;

/** `/plan` (FE-09): ordered measures with cumulative grade path, impact/effort matrix and a link to the simulator. */
export default function PlanPage() {
  const { t } = useTranslation("plan");
  const ctx = useAnalysisCtx();
  const { data, isLoading, error, refetch } = useView<Plan>(ctx.analysisId, "view.plan", { retry: false });
  if (isLoading) return <LoadingState rows={4} />;
  if (error || !data) return <ErrorState error={error} onRetry={() => void refetch()} />;
  const byId = new Map(data.measures.map((m) => [m.id, m]));
  const ordered = data.steps.map((s) => ({ step: s, measure: byId.get(s.measureId) })).filter((x): x is { step: Schemas["PlanStep"]; measure: Measure } => Boolean(x.measure));

  return (
    <div className="space-y-4">
      <PageHeader
        title={t("title")}
        subtitle={data.statement || t("subtitle")}
        actions={
          data.simulatorAvailable ? (
            <Link to="../simulator" relative="path">
              <Button>
                <FlaskConical aria-hidden />
                {t("toSimulator")}
              </Button>
            </Link>
          ) : null
        }
      />
      {ordered.length ? (
        <>
          <GradePath plan={data} ordered={ordered} />
          <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
            <Card className="xl:col-span-2">
              <CardHeader title={t("measures.title")} subtitle={data.assumptionsNote} />
              <ol className="space-y-3">
                {ordered.map(({ step, measure }) => (
                  <MeasureItem key={measure.id} rank={step.rank} measure={measure} cumulative={step.cumulativeImpact.find((i) => i.dimension === "overall")} />
                ))}
              </ol>
            </Card>
            <MatrixChart plan={data} />
          </div>
        </>
      ) : (
        <EmptyState title={t("empty")} body={t("emptyBody")} />
      )}
    </div>
  );
}

function GradePath({ plan, ordered }: { plan: Plan; ordered: { step: Schemas["PlanStep"]; measure: Measure }[] }) {
  const { t } = useTranslation("plan");
  const start = ordered[0]?.step.cumulativeImpact.find((i) => i.dimension === "overall");
  const option = useMemo<EChartsOption>(() => {
    const points = [start?.fromScore ?? null, ...ordered.map(({ step }) => step.cumulativeImpact.find((i) => i.dimension === "overall")?.toScore ?? null)];
    return {
      tooltip: { trigger: "axis" },
      xAxis: { type: "category", data: [t("path.today"), ...ordered.map(({ step }) => t("path.step", { n: step.rank }))] },
      yAxis: { type: "value", min: (v: { min: number }) => Math.max(0, Math.floor(v.min - 5)), max: (v: { max: number }) => Math.min(100, Math.ceil(v.max + 5)) },
      series: [{ type: "line", step: "end", data: points, label: { show: true } }],
    } as EChartsOption;
  }, [ordered, start, t]);
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2" aria-label={t("path.label")}>
        {plan.gradePath.map((g, i) => (
          <span key={i} className="inline-flex items-center gap-2">
            {i > 0 ? <span className="text-fg-secondary">→</span> : null}
            <GradeBadge grade={g as Grade} size="sm" />
          </span>
        ))}
      </div>
      <ChartFrame title={t("path.title")} subtitle={t("path.subtitle")} option={option} summary={plan.statement || plan.gradePath.join(" → ")} height={220} />
    </div>
  );
}

function MeasureItem({ rank, measure, cumulative }: { rank: number; measure: Measure; cumulative: Schemas["GradeImpact"] | undefined }) {
  const { t } = useTranslation("plan");
  const drawer = useDrawerState();
  const dimension = measure.expectedImpact.find((i) => i.dimension !== "overall") ?? measure.expectedImpact[0];
  return (
    <li className="rounded-md border border-border p-3">
      <div className="flex flex-wrap items-start gap-3">
        <span className="flex size-7 shrink-0 items-center justify-center rounded-full bg-chip text-small font-semibold text-fg">{rank}</span>
        <div className="min-w-0 flex-1 space-y-1">
          <p className="text-body font-semibold text-fg">{measure.title}</p>
          <p className="text-small text-fg-secondary">{measure.rationale}</p>
          <div className="flex flex-wrap items-center gap-2">
            <ImpactChip impact={dimension} />
            <EffortChip effort={measure.effort} />
            <span className="text-caption text-fg-secondary">{t(`type.${measure.type}`, { defaultValue: measure.type })}</span>
            {cumulative ? (
              <span className="inline-flex items-center gap-1 text-caption text-fg-secondary">
                {t("measures.after")} <GradeBadge grade={cumulative.toGrade} size="sm" /> ({formatNumber(cumulative.toScore, 0)})
              </span>
            ) : null}
          </div>
          {measure.actions.length ? (
            <ul className="list-disc pl-5 text-small text-fg">
              {measure.actions.map((a, i) => (
                <li key={i}>{a.label}</li>
              ))}
            </ul>
          ) : null}
          <div className="flex flex-wrap gap-3 text-caption">
            {measure.findingFingerprints.map((fp, i) => (
              <button key={fp} type="button" onClick={() => drawer.openFinding(fp)} className="text-link hover:underline">
                {t("measures.finding", { n: i + 1 })}
              </button>
            ))}
          </div>
          {measure.assumptions.length ? (
            <details className="text-caption text-fg-secondary">
              <summary className="cursor-pointer text-link">{t("common:why.title")}</summary>
              <ul className="mt-1 list-disc pl-5">
                {measure.assumptions.map((a) => (
                  <li key={a}>{a}</li>
                ))}
              </ul>
              {measure.literature.length ? <p className="mt-1 font-mono">{measure.literature.join(", ")}</p> : null}
            </details>
          ) : null}
        </div>
      </div>
    </li>
  );
}

function MatrixChart({ plan }: { plan: Plan }) {
  const { t } = useTranslation("plan");
  const rank = useMemo(() => new Map(plan.steps.map((s) => [s.measureId, s.rank])), [plan.steps]);
  const effort = new Map(plan.measures.map((m) => [m.id, EFFORT_POINTS[m.effort]]));
  const option = useMemo<EChartsOption>(() => {
    const maxE = Math.max(1, ...plan.matrix.map((p) => p.effortPoints));
    const maxI = Math.max(1, ...plan.matrix.map((p) => p.impact));
    return {
      tooltip: { formatter: (p: { data: [number, number, number, string] }) => `${t("matrix.measure", { n: p.data[2] })}: ${t(`matrix.q.${p.data[3]}`)}` },
      xAxis: { type: "value", name: t("matrix.effort"), max: maxE * 1.1 },
      yAxis: { type: "value", name: t("matrix.impact"), max: maxI * 1.1 },
      series: [
        {
          type: "scatter",
          symbolSize: 22,
          label: { show: true, formatter: (p: { data: number[] }) => String(p.data[2]) },
          data: plan.matrix.map((p) => [p.effortPoints, p.impact, rank.get(p.measureId) ?? 0, p.quadrant]),
          markLine: { silent: true, symbol: "none", lineStyle: { type: "dashed" }, data: [{ xAxis: maxE / 2 }, { yAxis: maxI / 2 }] },
        },
      ],
    } as unknown as EChartsOption;
  }, [plan, rank, t]);
  const summary = plan.matrix.map((p) => `${t("matrix.measure", { n: rank.get(p.measureId) ?? "?" })}: ${t(`matrix.q.${p.quadrant}`)} (${formatNumber(effort.get(p.measureId) ?? p.effortPoints)})`).join("; ");
  return <ChartFrame title={t("matrix.title")} subtitle={t("matrix.subtitle")} option={option} summary={summary} explanation={t("matrix.explain")} height={300} />;
}
