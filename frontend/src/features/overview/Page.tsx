/**
 * Overview (FE-02): the overall score (1–100), a short summary, the analysed commit, the six areas with their
 * scores (each explains on click how it is aggregated from metrics) and the trends over the analysed history.
 */
import { Bot, ChevronDown, ChevronUp, FileText, GitCommitHorizontal } from "lucide-react";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";

import { useAnalysisCtx } from "../../app/analysis-context";
import type { Schemas } from "../../lib/api";
import { cn } from "../../lib/cn";
import { formatDateTime, formatNumber, formatPercent } from "../../lib/format";
import { useOverview } from "../../lib/queries";
import { useUrlState } from "../../lib/url-state";
import { Badge, Card, CardHeader, displayScore, ErrorState, LoadingState, PageHeader, ScoreBadge, scoreTone, TimeSeriesChart, ui, type TimeSeries } from "../../ui";
import { ExportMenu } from "./ExportMenu";
import { ManagementSummaryButton } from "./ManagementSummaryButton";

type Overview = Schemas["OverviewView"];
type Area = Schemas["DimensionSummary"];
type Point = Schemas["HistoryPoint"];

const DIMENSIONS = ["modularity", "analysability", "modifiability", "testability", "security", "knowledge"] as const;
const TONE_TEXT = { good: "text-grade-a", fair: "text-grade-c", poor: "text-grade-e", none: "text-fg-secondary" } as const;

const toSeries = (points: Point[] | undefined) => (points ?? []).map((p) => ({ date: p.date, value: p.value === null ? null : Math.round(p.value * 10) / 10 }));

export default function OverviewPage() {
  const ctx = useAnalysisCtx();
  const { data, isLoading, error, refetch } = useOverview(ctx.analysisId);
  const [{ area }, setUrl] = useUrlState(["area"] as const);
  if (isLoading) return <LoadingState rows={4} />;
  if (error || !data) return <ErrorState error={error} onRetry={() => void refetch()} />;
  const selected = data.dimensions.find((d) => d.dimension === area) ?? null;

  return (
    <div className="space-y-4">
      <PageHeader
        title="Overview"
        subtitle={ctx.project?.name}
        actions={
          <div className="flex flex-wrap items-center gap-2">
            <ManagementSummaryButton />
            <ExportMenu analysisId={ctx.analysisId} />
          </div>
        }
      />
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Hero data={data} />
        <LastCommit commit={data.lastCommit} />
      </div>
      <section aria-label="Areas" className="space-y-3">
        <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
          {data.dimensions.map((d) => (
            <AreaTile key={d.dimension} area={d} active={area === d.dimension} onClick={() => setUrl({ area: area === d.dimension ? null : d.dimension }, { replace: true })} />
          ))}
        </div>
        {selected ? <Aggregation area={selected} /> : <p className="text-caption text-fg-secondary">Every area score is an aggregation of several metrics – select an area to see how it is formed.</p>}
      </section>
      <Trends data={data} />
    </div>
  );
}

function Hero({ data }: { data: Overview }) {
  const llm = data.summary.provenance === "llm";
  return (
    <Card className="flex flex-col gap-5 sm:flex-row sm:items-center xl:col-span-2">
      <ScoreBadge score={data.overall.score} size="xl" />
      <div className="min-w-0 flex-1 space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <h2 className="text-h2 text-fg">Overall score</h2>
          <span className="text-small text-fg-secondary">of 100 · confidence {formatPercent(data.overall.confidence)}</span>
        </div>
        <p className="text-body text-fg">{data.summary.text}</p>
        <Badge tone={llm ? "info" : "neutral"} title={llm ? "Written by the AI from the measured scores and findings" : "Generated from text templates (no AI configured)"}>
          {llm ? <Bot aria-hidden /> : <FileText aria-hidden />}
          {llm ? "AI summary" : "Template summary"}
        </Badge>
      </div>
    </Card>
  );
}

function LastCommit({ commit }: { commit: Overview["lastCommit"] }) {
  const rows: [string, React.ReactNode][] = [
    ["Commit", commit.url ? <a href={commit.url} target="_blank" rel="noreferrer noopener" className="font-mono text-link hover:underline">{commit.sha.slice(0, 10)}</a> : <code className="font-mono">{commit.sha.slice(0, 10)}</code>],
    ["Date", formatDateTime(commit.date)],
    ["Author", commit.author ?? "–"],
    ["Branch", commit.ref ?? "–"],
    ["Changes", commit.filesChanged === null || commit.filesChanged === undefined ? "–" : `${commit.filesChanged} files · +${commit.linesAdded ?? 0} / −${commit.linesDeleted ?? 0}`],
    ["History", commit.commitCount ? `${formatNumber(commit.commitCount)} commits` : "–"],
  ];
  return (
    <Card>
      <CardHeader title={<span className="inline-flex items-center gap-2"><GitCommitHorizontal aria-hidden className="size-5" />Analysed commit</span>} />
      {commit.message ? <p className="mb-3 line-clamp-2 text-small font-semibold text-fg" title={commit.message}>{commit.message}</p> : null}
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-small">
        {rows.map(([label, value]) => (
          <div key={label} className="contents">
            <dt className="text-fg-secondary">{label}</dt>
            <dd className="min-w-0 truncate text-fg">{value}</dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}

function AreaTile({ area, active, onClick }: { area: Area; active: boolean; onClick: () => void }) {
  const { t } = useTranslation();
  const value = displayScore(area.score);
  return (
    <button
      type="button"
      onClick={onClick}
      aria-expanded={active}
      className={cn("rounded-lg border bg-surface p-4 text-left shadow-xs transition-colors hover:bg-surface-subtle", active ? "border-brand-700 ring-2 ring-brand-700/20" : "border-border")}
    >
      <span className="flex items-center justify-between gap-2">
        <span className="truncate text-overline uppercase text-fg-secondary">{t(`dimension.${area.dimension}`)}</span>
        {active ? <ChevronUp aria-hidden className="size-4 text-fg-secondary" /> : <ChevronDown aria-hidden className="size-4 text-fg-secondary" />}
      </span>
      <span className={cn("mt-2 block text-kpi tabular-nums", TONE_TEXT[scoreTone(area.score)])}>{value ?? "–"}</span>
    </button>
  );
}

function Aggregation({ area }: { area: Area }) {
  const { t } = useTranslation();
  const rated = area.metrics.filter((m) => m.score !== null && m.score !== undefined);
  return (
    <Card>
      <CardHeader
        title={`How the ${t(`dimension.${area.dimension}`)} score is formed`}
        subtitle={`Weighted mean of the scores of ${rated.length} of ${area.metrics.length} metrics (each metric is rated 1–100 against literature thresholds). The area weighs ${formatPercent(area.weight)} in the overall score; missing metrics lower the confidence (${formatPercent(area.confidence)}), they never count as 0.`}
      />
      {area.metrics.length ? (
        <ui.Table>
          <ui.TableHeader>
            <ui.TableRow>
              <ui.TableHead>Metric</ui.TableHead>
              <ui.TableHead className="text-right">Measured value</ui.TableHead>
              <ui.TableHead className="text-right">Metric score</ui.TableHead>
              <ui.TableHead className="w-48">Weight</ui.TableHead>
            </ui.TableRow>
          </ui.TableHeader>
          <ui.TableBody>
            {area.metrics.map((m) => (
              <ui.TableRow key={m.metricId}>
                <ui.TableCell>
                  <p className="font-semibold">{m.name}</p>
                  {m.oneLiner ? <p className="text-caption text-fg-secondary">{m.oneLiner}</p> : null}
                </ui.TableCell>
                <ui.TableCell className="text-right tabular-nums">{m.value === null || m.value === undefined ? "not available" : m.unit === "ratio" ? formatPercent(m.value, 1) : formatNumber(m.value, 2)}</ui.TableCell>
                <ui.TableCell className={cn("text-right font-semibold tabular-nums", TONE_TEXT[scoreTone(m.score)])}>{displayScore(m.score) ?? "–"}</ui.TableCell>
                <ui.TableCell>
                  <div className="flex items-center gap-2">
                    <ui.Progress value={m.weight * 100} className="h-1.5" label={`Weight ${formatPercent(m.weight)}`} />
                    <span className="w-10 text-right text-caption tabular-nums text-fg-secondary">{formatPercent(m.weight)}</span>
                  </div>
                </ui.TableCell>
              </ui.TableRow>
            ))}
          </ui.TableBody>
        </ui.Table>
      ) : (
        <p className="text-small text-fg-secondary">This area has no metric-based rating for this analysis.</p>
      )}
    </Card>
  );
}

function Trends({ data }: { data: Overview }) {
  const { t } = useTranslation();
  const [choice, setChoice] = useState<string>("all");
  const history = useMemo(() => data.history ?? { overall: [], dimensions: {}, driftScore: [], cognitiveComplexity: [], cutoffDate: null }, [data.history]);
  const marker = history.cutoffDate ? { date: history.cutoffDate, label: "AI era cutoff" } : null;
  const areaSeries = useMemo<TimeSeries[]>(() => {
    const dims = (history.dimensions ?? {}) as Record<string, Point[]>;
    if (choice === "overall") return [{ name: "Overall score", points: toSeries(history.overall) }];
    const keys = choice === "all" ? DIMENSIONS.filter((d) => dims[d]) : [choice];
    return keys.map((d) => ({ name: t(`dimension.${d}`), points: toSeries(dims[d]) }));
  }, [choice, history, t]);
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <TimeSeriesChart
          title="Drift score over time"
          subtitle="Share of the tracked quality metrics that are worse than their baseline band (0 = no drift)"
          series={[{ name: "Drift score", points: toSeries(history.driftScore) }]}
          unit="%"
          yMin={0}
          yMax={100}
          marker={marker}
        />
        <TimeSeriesChart
          title="Cognitive complexity over time"
          subtitle="Mean cognitive complexity per function (lower is easier to read)"
          series={[{ name: "Mean cognitive complexity", points: toSeries(history.cognitiveComplexity) }]}
          yMin={0}
          marker={marker}
          valueDigits={1}
        />
      </div>
      <TimeSeriesChart
        title="Area scores over time"
        subtitle="Score (1–100) per analysed snapshot"
        series={areaSeries}
        yMin={0}
        yMax={100}
        marker={marker}
        height={300}
        actions={
          <ui.Select
            label="Area"
            value={choice}
            onValueChange={setChoice}
            options={[{ value: "all", label: "All six areas" }, { value: "overall", label: "Overall score" }, ...DIMENSIONS.map((d) => ({ value: d, label: t(`dimension.${d}`) }))]}
          />
        }
      />
    </div>
  );
}
