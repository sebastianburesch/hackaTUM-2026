import { FolderGit2, Plus, RefreshCw, Trash2 } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate } from "react-router";

import type { ProjectOut } from "../../lib/api";
import { formatDate, shortSha } from "../../lib/format";
import { useAnalysis, useProjects } from "../../lib/queries";
import { Badge, Button, Card, EmptyState, ErrorState, LiveDot, ScoreBadge, LoadingState, PageHeader, Sparkline, TrendIndicator } from "../../ui";
import { headline, runUrl, runUrlFor, useDeleteProject, useProjectAnalyses, useStartAnalysis, type AnalysisSummary } from "./api";
import { EXAMPLES } from "./examples";

interface Trend {
  delta_score?: number | null;
  direction?: "up" | "down" | "flat" | null;
  within_noise?: boolean;
}

/** Ebene 0 (FE-01, Abschnitt 29): one card per project with score, trend, sparkline, status and actions. */
export default function ProjectsPage() {
  const { t } = useTranslation("projects");
  const navigate = useNavigate();
  const { data, isLoading, error, refetch } = useProjects();
  return (
    <div className="space-y-6">
      <PageHeader
        title={t("title")}
        subtitle={t("subtitle")}
        actions={
          <Link to="/projects/new">
            <Button variant="primary">
              <Plus aria-hidden />
              {t("new")}
            </Button>
          </Link>
        }
      />
      {isLoading ? <LoadingState /> : null}
      {error ? <ErrorState error={error} onRetry={() => void refetch()} /> : null}
      {data && data.length === 0 ? (
        <EmptyState
          icon={<FolderGit2 aria-hidden className="size-6" />}
          title={t("empty")}
          body={t("emptyBody")}
          action={
            <div className="flex flex-wrap justify-center gap-2">
              {EXAMPLES.map((example) => (
                <Button key={example.id} size="sm" onClick={() => void navigate(`/projects/new?example=${example.id}`)}>
                  {t(`examples.${example.id}`)}
                </Button>
              ))}
            </div>
          }
        />
      ) : null}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {data?.filter((p) => !p.archived).map((project) => <ProjectCard key={project.id} project={project} />)}
      </div>
    </div>
  );
}

function scoreSeries(history: AnalysisSummary[] | undefined, kind: string, repoKey: string | null): (number | null)[] {
  return (history ?? [])
    .filter((a) => a.status === "succeeded" && a.kind === kind && (kind === "system" || a.repoKey === repoKey))
    .sort((a, b) => (a.commitDate ?? "").localeCompare(b.commitDate ?? ""))
    .map((a) => (typeof a.summary?.score === "number" ? a.summary.score : null));
}

function ProjectCard({ project }: { project: ProjectOut }) {
  const { t } = useTranslation("projects");
  const navigate = useNavigate();
  const history = useProjectAnalyses(project.id);
  const start = useStartAnalysis();
  const remove = useDeleteProject();
  const [confirming, setConfirming] = useState(false);

  const latest = headline(project.latestAnalyses);
  const active = project.latestAnalyses.find((a) => a.status === "running" || a.status === "queued");
  const failed = !active && project.latestAnalyses.find((a) => a.status === "failed");
  const score = (latest?.summary?.score as number | undefined) ?? null;
  const trend = (latest?.summary?.trend ?? {}) as Trend;
  const series = latest ? scoreSeries(history.data, latest.kind, latest.repoKey) : [];

  const reanalyse = () =>
    start.mutate(project.id, {
      onSuccess: (out) => {
        const url = runUrlFor(out);
        if (url) void navigate(url);
      },
    });

  return (
    <Card className="group relative flex items-start gap-4 transition-[border-color,box-shadow,background-color] duration-150 hover:border-brand-700/50 hover:bg-surface-subtle/40 hover:shadow-md has-[a:focus-visible]:border-brand-700">
      <ScoreBadge score={score} size="lg" />
      <div className="min-w-0 flex-1">
        <div className="flex items-start justify-between gap-2">
          <Link to={latest ? `/projects/${project.id}/a/${latest.id}` : `/projects/${project.id}`} className="text-h3 text-fg transition-colors group-hover:text-brand-700 after:absolute after:inset-0 after:rounded-lg after:content-[''] focus-visible:outline-none">
            {project.name}
          </Link>
          <div className="flex items-center gap-2">
            <TrendIndicator delta={trend.delta_score ?? null} direction={trend.direction ?? null} withinNoise={trend.within_noise ?? true} />
            <Sparkline values={series} label={t("sparkline")} />
          </div>
        </div>
        <ul className="mt-1 space-y-0.5">
          {project.repos.map((repo) => (
            <li key={repo.id} className="text-small text-fg-secondary">
              {repo.owner}/{repo.repo} <span className="text-caption">· {t(`role.${repo.role}`, { defaultValue: repo.role })}</span>
            </li>
          ))}
        </ul>
        <div className="mt-2 flex flex-wrap items-center gap-2 text-caption text-fg-secondary">
          {latest ? (
            <span>
              {formatDate(latest.commitDate ?? latest.finishedAt)} · <code className="font-mono">{shortSha(latest.commitSha)}</code>
            </span>
          ) : null}
          {active ? <ActiveStatus analysisId={active.id} status={active.status} /> : null}
          {failed ? <Badge tone="danger">{t("common:status.failed")}</Badge> : null}
          {latest && !active && !failed ? <Badge tone="success">{t("common:status.succeeded")}</Badge> : null}
          {latest?.summary?.stubbed ? <Badge tone="warning">{t("common:topbar.stubbed")}</Badge> : null}
        </div>
        <div className="relative z-10 mt-3 flex flex-wrap items-center gap-2">
          {active?.jobId ? (
            <Link to={runUrl(active.jobId, [[active.jobId, active.id]])}>
              <Button size="sm">{t("progress")}</Button>
            </Link>
          ) : (
            <Button size="sm" onClick={reanalyse} disabled={start.isPending}>
              <RefreshCw aria-hidden />
              {t("reanalyse")}
            </Button>
          )}
          {confirming ? (
            <>
              <span className="text-caption text-fg">{t("deleteConfirm")}</span>
              <Button size="sm" variant="brand" onClick={() => remove.mutate(project.id)} disabled={remove.isPending}>
                {t("deleteYes")}
              </Button>
              <Button size="sm" variant="ghost" onClick={() => setConfirming(false)}>
                {t("cancel")}
              </Button>
            </>
          ) : (
            <Button size="sm" variant="ghost" onClick={() => setConfirming(true)}>
              <Trash2 aria-hidden />
              {t("delete")}
            </Button>
          )}
        </div>
        {start.error ? <p className="mt-2 text-caption text-danger-text">{start.error.message}</p> : null}
        {remove.error ? <p className="mt-2 text-caption text-danger-text">{remove.error.message}</p> : null}
      </div>
    </Card>
  );
}

/** Running/queued badge with the current stage ("Stufe 3/7"). */
function ActiveStatus({ analysisId, status }: { analysisId: string; status: string }) {
  const { t } = useTranslation("projects");
  const analysis = useAnalysis(analysisId);
  const stages = analysis.data?.stages ?? [];
  const current = stages.reduce((max, s) => (Object.values(s.counts).some((n) => n > 0) ? Math.max(max, s.stage) : max), 0);
  return (
    <Badge tone="outline">
      <LiveDot className="mr-0.5" />
      {t(`common:status.${status}`)}
      {current ? ` · ${t("stageOf", { stage: current, name: t(`common:stage.${current}`) })}` : ""}
    </Badge>
  );
}
