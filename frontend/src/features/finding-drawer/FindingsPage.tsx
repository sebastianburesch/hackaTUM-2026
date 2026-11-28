import { useTranslation } from "react-i18next";

import { useAnalysisCtx } from "../../app/analysis-context";
import type { FindingCardData, FindingOut } from "../../lib/api";
import { useFindings } from "../../lib/queries";
import { useDrawerState, useUrlState } from "../../lib/url-state";
import { ErrorState, FindingCard, LoadingState, PageHeader } from "../../ui";

function toCard(finding: FindingOut, rank: number | undefined): FindingCardData {
  return {
    fingerprint: finding.fingerprint,
    rank: rank ?? null,
    ruleId: finding.ruleId,
    title: finding.title,
    summary: finding.summary,
    dimension: finding.dimension,
    severity: finding.severity,
    isCandidate: finding.isCandidate,
    impact: finding.impact?.find((i) => i.dimension === "overall") ?? null,
    effort: finding.effort ?? null,
    primaryEntity: finding.entityIds[0] ?? null,
    primarySpan: finding.primarySpan ?? null,
    bundled: [],
    verdict: finding.judgement?.verdict ?? null,
  };
}

/** Minimal findings list (backbone version): ranked, filterable via URL (`?dimension=&severity=&rule=`). */
export default function FindingsPage() {
  const { t } = useTranslation("finding-drawer");
  const ctx = useAnalysisCtx();
  const [filters] = useUrlState(["dimension", "severity", "rule", "repo", "q"] as const);
  const params = Object.fromEntries(Object.entries(filters).filter(([, v]) => v)) as Record<string, string>;
  const { data, isLoading, error } = useFindings(ctx.analysisId, { ...params, limit: 200 });
  const drawer = useDrawerState();
  return (
    <div className="space-y-6">
      <PageHeader title={t("title")} subtitle={data ? t("total", { count: data.total }) : undefined} />
      {isLoading ? <LoadingState /> : null}
      {error ? <ErrorState error={error} /> : null}
      <div className="space-y-2">
        {data?.items.map((finding, index) => (
          <FindingCard key={finding.fingerprint} variant="full" finding={toCard(finding, data.ranks[index])} onOpen={drawer.openFinding} active={drawer.finding === finding.fingerprint} />
        ))}
      </div>
    </div>
  );
}
