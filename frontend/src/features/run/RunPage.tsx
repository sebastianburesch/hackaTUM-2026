import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";
import { Link, useParams } from "react-router";

import { apiGet, type Schemas } from "../../lib/api";
import { useAnalysisEvents } from "../../lib/events";
import { formatDuration } from "../../lib/format";
import { useAnalysis } from "../../lib/queries";
import { Badge, Button, Card, ErrorState, LoadingState, PageHeader } from "../../ui";

type Job = Schemas["JobOut"];

/** Minimal live progress via SSE (backbone version, B5). Shows stages with step counts and the event log. */
export default function RunPage() {
  const { t } = useTranslation("run");
  const { jobId } = useParams();
  const job = useQuery({
    queryKey: ["job", jobId],
    queryFn: () => apiGet<Job>(`/jobs/${jobId}`),
    refetchInterval: (q) => (q.state.data && ["succeeded", "failed", "cancelled", "deduplicated"].includes(q.state.data.status) ? false : 2000),
  });
  const analysisId = (job.data?.resultRef?.analysis_id as string | undefined) ?? undefined;
  const payloadAnalysis = useAnalysis(analysisId);
  const { events, finished } = useAnalysisEvents(analysisId);
  const stages = payloadAnalysis.data?.stages ?? [];

  if (job.isLoading) return <LoadingState />;
  if (job.error) return <ErrorState error={job.error} />;
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("title")}
        subtitle={`${job.data?.type} · ${job.data?.status}`}
        actions={
          payloadAnalysis.data?.status === "succeeded" ? (
            <Link to={`/projects/${payloadAnalysis.data.projectId}/a/${payloadAnalysis.data.id}`}>
              <Button variant="primary">{t("open")}</Button>
            </Link>
          ) : null
        }
      />
      <Card>
        <ol className="grid grid-cols-1 gap-2 sm:grid-cols-7">
          {[1, 2, 3, 4, 5, 6, 7].map((stage) => {
            const counts = stages.find((s) => s.stage === stage)?.counts ?? {};
            const done = Object.values(counts).reduce((a, b) => a + b, 0);
            return (
              <li key={stage} className="rounded-md border border-border p-3">
                <p className="text-overline uppercase text-fg-secondary">{stage}</p>
                <p className="text-small font-semibold text-fg">{t(`common:stage.${stage}`)}</p>
                <p className="text-caption text-fg-secondary">{done ? t("steps", { count: done }) : "–"}</p>
              </li>
            );
          })}
        </ol>
      </Card>
      <Card>
        <div className="mb-3 flex items-center gap-2">
          <h2 className="text-h3 text-fg">{t("events")}</h2>
          {finished ? <Badge tone={finished === "done" ? "success" : "danger"}>{t(`common:status.${finished === "done" ? "succeeded" : "failed"}`)}</Badge> : null}
        </div>
        <ul className="max-h-96 space-y-1 overflow-y-auto font-mono text-caption">
          {events
            .filter((e) => e.event === "step_finished")
            .map((e, i) => (
              <li key={i} className="flex gap-3 text-fg-secondary">
                <span className="w-56 truncate text-fg">{String(e.data.step ?? "")}</span>
                <span>{String(e.data.status ?? "")}</span>
                <span>{formatDuration(Number(e.data.durationMs ?? e.data.duration_ms ?? 0))}</span>
              </li>
            ))}
        </ul>
      </Card>
    </div>
  );
}
