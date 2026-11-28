import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { useAnalysisCtx } from "../../app/analysis-context";
import { formatDate, shortSha } from "../../lib/format";
import { useOverview } from "../../lib/queries";
import { useDrawerState } from "../../lib/url-state";
import { Card, CardHeader, CoverageChip, DimensionTile, ErrorState, FindingCard, GradeBadge, LoadingState, TrendIndicator } from "../../ui";

/** Minimal overview (backbone version for B5): hero, six dimension tiles, top 5 "Zuerst beheben", plan teaser. */
export default function OverviewPage() {
  const { t } = useTranslation("overview");
  const ctx = useAnalysisCtx();
  const { data, isLoading, error, refetch } = useOverview(ctx.analysisId);
  const drawer = useDrawerState();
  if (isLoading) return <LoadingState rows={4} />;
  if (error || !data) return <ErrorState error={error} onRetry={() => void refetch()} />;
  const { hero } = data;
  return (
    <div className="space-y-6">
      <Card className="flex flex-col gap-5 md:flex-row md:items-center">
        <GradeBadge grade={hero.overall.grade} size="xl" capped={hero.overall.capped} />
        <div className="min-w-0 flex-1 space-y-2">
          <div className="flex flex-wrap items-center gap-3">
            <h1 className="text-h1 text-fg">{hero.gradeLabel}</h1>
            <TrendIndicator delta={hero.overall.trend?.deltaScore} direction={hero.overall.trend?.direction} withinNoise={hero.overall.trend?.withinNoise} />
            {hero.overall.capped ? <span className="text-caption text-warning-text">{t("common:grade.capped")}</span> : null}
          </div>
          <p className="text-body text-fg">{hero.overall.verdict}</p>
          <ul className="space-y-1">
            {hero.managementSummary.sentences.map((sentence, i) => (
              <li key={i} className="text-small text-fg-secondary">
                {sentence.text}
              </li>
            ))}
          </ul>
          <div className="flex flex-wrap items-center gap-3 text-caption text-fg-secondary">
            <span>
              {t("common:topbar.commit")} <code className="font-mono">{shortSha(hero.commitSha)}</code> · {formatDate(hero.commitDate)}
            </span>
            <CoverageChip importRate={hero.coverage.importResolutionRate} gaps={hero.coverage.gaps?.length ?? 0} />
          </div>
        </div>
      </Card>

      <section aria-label={t("dimensions")} className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-3 2xl:grid-cols-6">
        {data.dimensions.map((dimension) => (
          <DimensionTile key={dimension.dimension} score={dimension} />
        ))}
      </section>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader
            title={t("fixFirst")}
            actions={
              <Link to="findings" className="text-small font-semibold text-link hover:underline">
                {t("allFindings")}
              </Link>
            }
          />
          <div className="space-y-2">
            {data.topFindings.map((finding) => (
              <FindingCard key={finding.fingerprint} finding={finding} onOpen={drawer.openFinding} active={drawer.finding === finding.fingerprint} />
            ))}
          </div>
        </Card>
        <Card>
          <CardHeader title={t("plan")} />
          <p className="text-body text-fg">{data.planTeaser.statement || t("noPlan")}</p>
          <p className="mt-2 text-caption text-fg-secondary">{t("measures", { count: data.planTeaser.measureCount })}</p>
        </Card>
      </div>
    </div>
  );
}
