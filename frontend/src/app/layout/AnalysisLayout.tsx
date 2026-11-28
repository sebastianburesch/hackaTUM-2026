/** Route element for `/projects/:pid/a/:aid/*`: loading, error and "not ready yet" states before any
 * feature page renders, so features can rely on a succeeded analysis via `useAnalysisCtx()`. */
import { useTranslation } from "react-i18next";
import { Link, Outlet, useParams } from "react-router";

import { useAnalysis } from "../../lib/queries";
import { Button, Card, EmptyState, ErrorState, LoadingState } from "../../ui";
import { useOptionalAnalysisCtx } from "../analysis-context";

export function AnalysisLayout() {
  const { t } = useTranslation();
  const { aid } = useParams();
  const { error, refetch } = useAnalysis(aid);
  const ctx = useOptionalAnalysisCtx();

  if (error) return <ErrorState error={error} onRetry={() => void refetch()} />;
  if (!ctx) return <LoadingState rows={4} />;
  if (ctx.analysis.status !== "succeeded") {
    const { jobId } = ctx.analysis;
    return (
      <Card>
        <EmptyState
          title={t("state.notReady", { status: t(`status.${ctx.analysis.status}`) })}
          action={
            jobId ? (
              <Link to={`/runs/${jobId}`}>
                <Button variant="brand">{t("status.running")}</Button>
              </Link>
            ) : undefined
          }
        />
      </Card>
    );
  }
  return <Outlet />;
}
