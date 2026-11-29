import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Check, X } from "lucide-react";
import { useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useParams, useSearchParams } from "react-router";

import { apiGet, type Schemas } from "../../lib/api";
import { cn } from "../../lib/cn";
import { useAnalysisEvents } from "../../lib/events";
import { formatDuration, formatPercent, shortSha } from "../../lib/format";
import { useAnalysis, useProjects } from "../../lib/queries";
import { Badge, Button, Card, ErrorState, LiveDot, LoadingState, PageHeader, ScoreBadge, Skeleton, Spinner, ui } from "../../ui";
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
  // Without it (bookmarked or shared link), find the analysis whose job this is in the project list.
  const resolved = (job?.resultRef?.analysis_id as string | undefined) ?? known;
  const projects = useProjects();
  const analysisId =
    resolved ?? projects.data?.flatMap((p) => p.latestAnalyses).find((a) => a.jobId === jobId)?.id;
  if (!job || (!analysisId && projects.isLoading)) return <Skeleton className="h-40 w-full" />;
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
  const model = useMemo(() => buildRunModel(events, analysis.data?.stages ?? [], status, analysis.data?.commitSha), [events, analysis.data?.stages, status, analysis.data?.commitSha]);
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
          <RunStatus status={status} />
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

      <Pipeline stages={model.stages} planned={planned} shown={shown} onSelect={setSelected} status={status} history={model.historyActive ? model.snapshot : null} />

      {model.cacheHitRate !== null ? (
        <div className="flex flex-wrap gap-4 text-small text-fg-secondary">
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
/** Status next to the run title: live dot while running, plain icon once finished. */
function RunStatus({ status }: { status: string }) {
  const { t } = useTranslation("run");
  const live = status === "running" || status === "queued";
  return (
    <span className={cn("inline-flex h-6 items-center gap-1.5 rounded-md border border-border px-2 text-caption font-medium", status === "failed" ? "text-danger-text" : "text-fg")}>
      {live ? <LiveDot /> : status === "succeeded" ? <Check aria-hidden className="size-3.5 text-brand-700" /> : status === "failed" ? <X aria-hidden className="size-3.5" /> : null}
      {t(`common:status.${status}`, { defaultValue: status })}
    </span>
  );
}

function StageMarker({ state, index }: { state: StageState; index: number }) {
  if (state === "running") return <Spinner className="size-6" />;
  if (state === "done") {
    return (
      <span className="flex size-6 items-center justify-center rounded-full bg-brand-700 text-brand-50">
        <Check aria-hidden className="size-3.5" strokeWidth={3} />
      </span>
    );
  }
  if (state === "failed") {
    return (
      <span className="flex size-6 items-center justify-center rounded-full bg-danger-text text-surface">
        <X aria-hidden className="size-3.5" strokeWidth={3} />
      </span>
    );
  }
  return <span className="flex size-6 items-center justify-center rounded-full border border-border text-caption tabular-nums text-fg-secondary">{index}</span>;
}

/** The seven stages as a segmented pipeline: one card per stage with marker, name, fill bar and step count. */
function Pipeline({ stages, planned, shown, onSelect, status, history }: { stages: RunModel["stages"]; planned: Map<number, number>; shown: number; onSelect: (stage: number) => void; status: string; history: RunModel["snapshot"] }) {
  const { t } = useTranslation("run");
  const rows = stages.map((s) => {
    const finished = Object.entries(s.counts).reduce((sum, [k, n]) => sum + (FINISHED_STEP.has(k) ? n : 0), 0);
    const total = Math.max(planned.get(s.stage) ?? 0, finished, Object.values(s.counts).reduce((a, b) => a + b, 0));
    const share = s.state === "done" ? 1 : total ? finished / total : 0;
    return { ...s, finished, total, share };
  });
  const totalPlanned = rows.reduce((sum, r) => sum + r.total, 0);
  const headOverall = status === "succeeded" ? 1 : totalPlanned ? rows.reduce((sum, r) => sum + (r.state === "done" ? r.total : Math.min(r.finished, r.total)), 0) / totalPlanned : 0;
  // Phase B (historic snapshots) runs before the HEAD stages: the bar shows snapshot progress meanwhile.
  const overall = history ? (history.total ? (history.index - 1) / history.total : 0) : headOverall;
  const running = rows.find((r) => r.state === "running");
  const live = status === "running" || status === "queued";
  return (
    <div className="space-y-4">
      <div className="space-y-2">
        <div className="flex items-baseline justify-between gap-3 text-small">
          <span className="flex items-center gap-2 text-fg-secondary">
            {history ? <Spinner className="size-4" /> : null}
            {history ? (
              history.total ? t("historyProgress", { index: history.index, total: history.total }) : t("historyRunning")
            ) : running ? t("currentStage", { stage: running.stage, total: rows.length, name: t(`common:stage.${running.stage}`) }) : t(`common:status.${status}`, { defaultValue: status })}
          </span>
          <span className="font-semibold tabular-nums text-fg">{formatPercent(overall)}</span>
        </div>
        <ui.Progress
          value={overall * 100}
          label={t("stages")}
          className="h-1.5"
          indicatorClassName={cn(status === "failed" ? "bg-danger-text" : "bg-brand-700", live && "progress-shimmer")}
        />
      </div>
      <div className="overflow-x-auto pb-1">
        <ol className="grid min-w-[720px] grid-cols-7 gap-2" aria-label={t("stages")}>
          {rows.map((r) => (
            <li key={r.stage}>
              <button
                type="button"
                onClick={() => onSelect(r.stage)}
                aria-pressed={shown === r.stage}
                aria-label={`${t(`common:stage.${r.stage}`)}: ${t(`stage.${r.state}`)}`}
                className={cn(
                  "flex h-full w-full flex-col gap-3 rounded-md border p-3 text-left transition-colors",
                  shown === r.stage ? "border-brand-700 bg-surface-subtle" : "border-border hover:bg-surface-subtle",
                )}
              >
                <StageMarker state={r.state} index={r.stage} />
                <span className={cn("text-small font-medium", r.state === "pending" ? "text-fg-secondary" : "text-fg")}>{t(`common:stage.${r.stage}`)}</span>
                <span className="mt-auto space-y-1.5">
                  <span className="block h-1 overflow-hidden rounded-full bg-track">
                    <span
                      className={cn("block h-full rounded-full transition-[width] duration-500", r.state === "failed" ? "bg-danger-text" : "bg-brand-700", r.state === "running" && "progress-shimmer")}
                      style={{ width: `${Math.round(r.share * 100)}%` }}
                    />
                  </span>
                  <span className="block text-caption tabular-nums text-fg-secondary">
                    {r.state === "done" ? t("stageState.done") : r.state === "failed" ? t("stageState.failed") : r.total ? t("stepsOf", { done: Math.min(r.finished, r.total), total: r.total }) : t("stageState.pending")}
                  </span>
                </span>
              </button>
            </li>
          ))}
        </ol>
      </div>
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
