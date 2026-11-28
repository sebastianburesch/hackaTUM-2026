import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Check, Circle, Loader2, X } from "lucide-react";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useParams, useSearchParams } from "react-router";

import { apiGet, type Schemas } from "../../lib/api";
import { cn } from "../../lib/cn";
import { useAnalysisEvents } from "../../lib/events";
import { formatDuration, formatPercent, shortSha } from "../../lib/format";
import { useAnalysis } from "../../lib/queries";
import { Badge, Button, Card, ErrorState, LoadingState, PageHeader, ScoreBadge, Skeleton, ui } from "../../ui";
import { buildRunModel, type RunModel, type StageState, type StepState } from "./progress";

type Job = Schemas["JobOut"];
const TERMINAL = ["succeeded", "failed", "cancelled", "deduplicated"];

function useJob(jobId: string | undefined) {
  return useQuery({
    queryKey: ["job", jobId],
    queryFn: () => apiGet<Job>(`/jobs/${jobId}`),
    enabled: Boolean(jobId),
    refetchInterval: (q) => (q.state.data && TERMINAL.includes(q.state.data.status) ? false : 2000),
  });
}

/** `/runs/:jobId` (FE-01): 7-stage stepper per repository and for the system, steps, timeline progress, preview. */
export default function RunPage() {
  const { t } = useTranslation("run");
  const { jobId } = useParams();
  const job = useJob(jobId);
  const [params] = useSearchParams();
  const known = useMemo(
    () => new Map((params.get("analyses") ?? "").split(",").filter(Boolean).map((pair) => pair.split(":") as [string, string])),
    [params],
  );

  if (job.isLoading) return <LoadingState />;
  if (job.error || !job.data) return <ErrorState error={job.error ?? new Error("job")} onRetry={() => void job.refetch()} />;
  const system = job.data.type === "system";
  return (
    <div className="space-y-6">
      <PageHeader title={t("title")} subtitle={t(system ? "subtitleSystem" : "subtitle", { count: job.data.dependsOn.length })} />
      {system ? job.data.dependsOn.map((id) => <JobRun key={id} jobId={id} known={known.get(id)} />) : null}
      <JobRun jobId={job.data.id} job={job.data} known={known.get(job.data.id)} primary />
    </div>
  );
}

function JobRun({ jobId, job: given, known, primary = false }: { jobId: string; job?: Job; known?: string; primary?: boolean }) {
  const { t } = useTranslation("run");
  const fetched = useJob(given ? undefined : jobId);
  const job = given ?? fetched.data;
  // While the job runs it has no result yet; the link carries the analysis id (`?analyses=job:analysis`).
  const analysisId = (job?.resultRef?.analysis_id as string | undefined) ?? known;
  if (!job) return <Skeleton className="h-40 w-full" />;
  if (!analysisId) {
    return (
      <Card>
        <p className="text-small text-fg-secondary">
          {t(`common:status.${job.status}`, { defaultValue: job.status })} · {job.type}
        </p>
        {job.error ? <ErrorDetails error={job.error} /> : null}
      </Card>
    );
  }
  return <AnalysisRun analysisId={analysisId} job={job} primary={primary} />;
}

const stageIcon: Record<StageState, typeof Check> = { pending: Circle, running: Loader2, done: Check, failed: X };
const stepTone: Record<StepState, "info" | "success" | "neutral" | "warning" | "danger"> = {
  running: "info",
  succeeded: "success",
  cached: "neutral",
  stubbed: "warning",
  skipped: "neutral",
  not_applicable: "neutral",
  failed: "danger",
};

function AnalysisRun({ analysisId, job, primary }: { analysisId: string; job: Job; primary: boolean }) {
  const { t } = useTranslation("run");
  const analysis = useAnalysis(analysisId);
  const { events, finished } = useAnalysisEvents(analysisId, !TERMINAL.includes(analysis.data?.status ?? ""));
  const status = analysis.data?.status ?? job.status;
  const model = useMemo(() => buildRunModel(events, analysis.data?.stages ?? [], status), [events, analysis.data?.stages, status]);
  const current = model.stages.find((s) => s.state === "running")?.stage ?? (status === "succeeded" ? 7 : 1);
  const [selected, setSelected] = useState<number | null>(null);
  const shown = selected ?? current;
  const label = analysis.data?.kind === "system" ? t("system") : (analysis.data?.repoKey ?? job.type);
  const error = analysis.data?.error ?? job.error;
  const planned = useMemo(() => new Map((analysis.data?.stages ?? []).map((st) => [st.stage, st.planned ?? 0])), [analysis.data?.stages]);

  return (
    <Card className="space-y-4">
      <header className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <h2 className="text-h3 text-fg">{label}</h2>
          <Badge tone={status === "succeeded" ? "success" : status === "failed" ? "danger" : "info"}>
            {status === "running" || status === "queued" ? <Loader2 aria-hidden className="animate-spin" /> : null}
            {t(`common:status.${status}`, { defaultValue: status })}
          </Badge>
          {analysis.data?.commitSha ? <code className="font-mono text-caption text-fg-secondary">{shortSha(analysis.data.commitSha)}</code> : null}
        </div>
        {status === "succeeded" && analysis.data ? (
          <Link to={`/projects/${analysis.data.projectId}/a/${analysis.data.id}`}>
            <Button variant={primary ? "primary" : "secondary"} size="sm">
              {t("open")}
            </Button>
          </Link>
        ) : null}
      </header>

      <Pipeline stages={model.stages} planned={planned} shown={shown} onSelect={setSelected} status={status} />

      {model.snapshot || model.cacheHitRate !== null ? (
        <div className="flex flex-wrap gap-4 text-small text-fg-secondary">
          {model.snapshot ? (
            <span>
              {t("snapshot", { index: model.snapshot.index, total: model.snapshot.total })}
              <progress className="ml-2 h-2 w-40 align-middle" value={model.snapshot.index} max={model.snapshot.total || 1} />
            </span>
          ) : null}
          {model.cacheHitRate !== null ? <span>{t("cacheHit", { rate: formatPercent(model.cacheHitRate) })}</span> : null}
        </div>
      ) : null}

      <StepList steps={model.steps.filter((s) => s.stage === shown)} stage={shown} counts={model.stages[shown - 1]?.counts ?? {}} />

      {(model.partialStage > 0 || status === "succeeded") && primary ? <Preview summary={analysis.data?.summary ?? null} ready={status === "succeeded"} /> : null}

      {error ? <ErrorDetails error={error} /> : null}
      {finished === "failed" && !error ? <p className="text-small text-danger-text">{t("failedGeneric")}</p> : null}
    </Card>
  );
}

const FINISHED_STEP = new Set(["succeeded", "cached", "stubbed", "skipped", "not_applicable", "failed"]);
const stageBar: Record<StageState, string> = { pending: "bg-track", running: "bg-info-text", done: "bg-success-text", failed: "bg-danger-text" };
const stageDot: Record<StageState, string> = {
  pending: "border-border bg-surface text-fg-secondary",
  running: "border-info-text bg-info-bg text-info-text",
  done: "border-success-text bg-success-text text-white",
  failed: "border-danger-text bg-danger-text text-white",
};

/** The seven stages as a connected pipeline: colour = state, bar = finished steps of the planned steps. */
function Pipeline({ stages, planned, shown, onSelect, status }: { stages: RunModel["stages"]; planned: Map<number, number>; shown: number; onSelect: (stage: number) => void; status: string }) {
  const { t } = useTranslation("run");
  const rows = stages.map((s) => {
    const finished = Object.entries(s.counts).reduce((sum, [k, n]) => sum + (FINISHED_STEP.has(k) ? n : 0), 0);
    const total = Math.max(planned.get(s.stage) ?? 0, finished, Object.values(s.counts).reduce((a, b) => a + b, 0));
    const share = s.state === "done" ? 1 : total ? finished / total : 0;
    return { ...s, finished, total, share };
  });
  const totalPlanned = rows.reduce((sum, r) => sum + r.total, 0);
  const overall = status === "succeeded" ? 1 : totalPlanned ? rows.reduce((sum, r) => sum + Math.min(r.finished, r.total), 0) / totalPlanned : 0;
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-3">
        <ui.Progress value={overall * 100} label={t("stages")} className="h-2.5" indicatorClassName={status === "failed" ? "bg-danger-text" : status === "succeeded" ? "bg-success-text" : "bg-info-text"} />
        <span className="w-12 text-right text-small font-semibold tabular-nums text-fg">{formatPercent(overall)}</span>
      </div>
      <ol className="flex items-stretch overflow-x-auto pb-1" aria-label={t("stages")}>
        {rows.map((r, i) => {
          const Icon = stageIcon[r.state];
          return (
            <li key={r.stage} className="flex min-w-28 flex-1 items-start">
              <button
                type="button"
                onClick={() => onSelect(r.stage)}
                aria-pressed={shown === r.stage}
                aria-label={`${t(`common:stage.${r.stage}`)}: ${t(`stage.${r.state}`)}`}
                className={cn("flex w-full flex-col items-center gap-1.5 rounded-md px-1 py-2 text-center", shown === r.stage && "bg-surface-subtle")}
              >
                <span className="flex w-full items-center">
                  <span className={cn("h-0.5 flex-1", i === 0 ? "bg-transparent" : rows[i - 1]?.state === "done" ? "bg-success-text" : "bg-border")} />
                  <span className={cn("flex size-9 shrink-0 items-center justify-center rounded-full border-2", stageDot[r.state])}>
                    <Icon aria-hidden className={cn("size-4", r.state === "running" && "animate-spin")} />
                  </span>
                  <span className={cn("h-0.5 flex-1", i === rows.length - 1 ? "bg-transparent" : r.state === "done" ? "bg-success-text" : "bg-border")} />
                </span>
                <span className="text-small font-semibold text-fg">{t(`common:stage.${r.stage}`)}</span>
                <span className="h-1.5 w-4/5 rounded-full bg-track">
                  <span className={cn("block h-1.5 rounded-full transition-all", stageBar[r.state])} style={{ width: `${Math.round(r.share * 100)}%` }} />
                </span>
                <span className="text-caption tabular-nums text-fg-secondary">{r.total ? `${Math.min(r.finished, r.total)} / ${r.total} steps` : "–"}</span>
              </button>
            </li>
          );
        })}
      </ol>
    </div>
  );
}

function StepList({ steps, stage, counts }: { steps: ReturnType<typeof buildRunModel>["steps"]; stage: number; counts: Record<string, number> }) {
  const { t } = useTranslation("run");
  if (!steps.length) {
    const summary = Object.entries(counts).filter(([, n]) => n > 0);
    return (
      <p className="text-small text-fg-secondary">
        {summary.length ? summary.map(([k, n]) => `${n} × ${t(`common:status.${k}`, { defaultValue: k })}`).join(" · ") : t("noSteps", { stage: t(`common:stage.${stage}`) })}
      </p>
    );
  }
  return (
    <ul className="divide-y divide-border rounded-md border border-border">
      {steps.map((s) => (
        <li key={s.step} className="flex items-center gap-3 px-3 py-1.5 text-small">
          <span className="min-w-0 flex-1 truncate font-mono text-fg">{s.step}</span>
          <span className="w-16 text-caption text-fg-secondary">{s.module.toUpperCase()}</span>
          <span className="w-20 text-right tabular-nums text-caption text-fg-secondary">{s.durationMs !== null ? formatDuration(s.durationMs) : ""}</span>
          <Badge tone={stepTone[s.state] ?? "neutral"}>{t(`common:status.${s.state}`, { defaultValue: s.state })}</Badge>
        </li>
      ))}
    </ul>
  );
}

function Preview({ summary, ready }: { summary: Record<string, unknown> | null; ready: boolean }) {
  const { t } = useTranslation("run");
  const score = (summary?.score as number | undefined) ?? null;
  const dims = (summary?.dimensionScores ?? summary?.dimension_scores ?? {}) as Record<string, number | null>;
  return (
    <section aria-label={t("preview")} className="rounded-md border border-dashed border-border p-4">
      <p className="mb-3 text-overline uppercase text-fg-secondary">{t("preview")}</p>
      <div className="flex items-center gap-4">
        {ready && score !== null ? <ScoreBadge score={score} size="lg" /> : <Skeleton className="size-14" />}
        <div className="grid flex-1 grid-cols-3 gap-2 sm:grid-cols-6">
          {ready && Object.keys(dims).length
            ? Object.entries(dims).map(([dim, g]) => (
                <div key={dim} className="flex items-center gap-2 text-caption text-fg-secondary">
                  <ScoreBadge score={g} size="sm" />
                  {t(`common:dimension.${dim}`)}
                </div>
              ))
            : Array.from({ length: 6 }, (_, i) => <Skeleton key={i} className="h-7" />)}
        </div>
      </div>
    </section>
  );
}

function ErrorDetails({ error }: { error: Record<string, unknown> }) {
  const { t } = useTranslation("run");
  const message = String(error.message ?? error.detail ?? error.reason ?? error.type ?? t("failedGeneric"));
  return (
    <div role="alert" className="rounded-md border border-danger-text/30 bg-danger-bg p-3">
      <p className="flex items-center gap-2 text-small font-semibold text-danger-text">
        <AlertTriangle aria-hidden className="size-4" />
        {message}
      </p>
      <details className="mt-2 text-caption text-fg-secondary">
        <summary className="cursor-pointer">{t("details")}</summary>
        <pre className="mt-2 overflow-x-auto whitespace-pre-wrap font-mono">{JSON.stringify(error, null, 2)}</pre>
      </details>
    </div>
  );
}
