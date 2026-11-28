import { FolderGit2, Plus } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { formatDate, shortSha } from "../../lib/format";
import { useProjects } from "../../lib/queries";
import { Badge, Button, Card, EmptyState, ErrorState, GradeBadge, LoadingState, PageHeader } from "../../ui";

/** Minimal level 0 (backbone version): project cards with grade and latest analysis. FE-01 replaces it. */
export default function ProjectsPage() {
  const { t } = useTranslation("projects");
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
      {data && data.length === 0 ? <EmptyState icon={<FolderGit2 aria-hidden className="size-6" />} title={t("empty")} body={t("emptyBody")} /> : null}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {data?.map((project) => {
          const latest = project.latestAnalyses.find((a) => a.status === "succeeded" && a.kind === "system") ?? project.latestAnalyses.find((a) => a.status === "succeeded");
          const running = project.latestAnalyses.find((a) => a.status === "running" || a.status === "queued");
          const grade = (latest?.summary?.grade as "A" | "B" | "C" | "D" | "E" | undefined) ?? null;
          return (
            <Card key={project.id} className="flex items-start gap-4">
              <GradeBadge grade={grade} size="lg" />
              <div className="min-w-0 flex-1">
                <Link to={latest ? `/projects/${project.id}/a/${latest.id}` : `/projects/${project.id}`} className="text-h3 text-fg hover:underline">
                  {project.name}
                </Link>
                <ul className="mt-1 space-y-0.5">
                  {project.repos.map((repo) => (
                    <li key={repo.id} className="text-small text-fg-secondary">
                      {repo.owner}/{repo.repo} <span className="text-caption">· {repo.role}</span>
                    </li>
                  ))}
                </ul>
                <div className="mt-2 flex flex-wrap items-center gap-2 text-caption text-fg-secondary">
                  {latest ? (
                    <span>
                      {formatDate(latest.finishedAt)} · <code className="font-mono">{shortSha(latest.commitSha)}</code>
                    </span>
                  ) : null}
                  {running ? <Badge tone="info">{t(`common:status.${running.status}`)}</Badge> : null}
                  {latest?.summary?.stubbed ? <Badge tone="warning">{t("common:topbar.stubbed")}</Badge> : null}
                </div>
              </div>
            </Card>
          );
        })}
      </div>
    </div>
  );
}
