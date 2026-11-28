/** `/projects/:pid` → newest analysis (system analysis first, otherwise the first repo; Abschnitt 28.2). */
import { useTranslation } from "react-i18next";
import { Link, Navigate, useParams } from "react-router";

import { useProject } from "../../lib/queries";
import { Button, Card, EmptyState, ErrorState, LoadingState } from "../../ui";

export function ProjectRedirect() {
  const { t } = useTranslation();
  const { pid } = useParams();
  const { data, isLoading, error } = useProject(pid);
  if (isLoading) return <LoadingState />;
  if (error || !data) return <ErrorState error={error ?? new Error(t("state.notFound"))} />;
  const latest = data.latestAnalyses;
  const target = latest.find((a) => a.kind === "system") ?? latest.find((a) => a.repoKey === data.repos[0]?.key) ?? latest[0];
  if (target) return <Navigate replace to={`/projects/${data.id}/a/${target.id}`} />;
  return (
    <Card>
      <EmptyState
        title={t("state.empty")}
        action={
          <Link to="/">
            <Button>{t("nav.projects")}</Button>
          </Link>
        }
      />
    </Card>
  );
}
