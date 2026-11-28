import { ChevronDown, ChevronUp } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { useAnalysisCtx } from "../../app/analysis-context";
import type { DimensionScore, OverviewView, Schemas } from "../../lib/api";
import { cn } from "../../lib/cn";
import { formatDate, formatNumber, shortSha } from "../../lib/format";
import { useOverview } from "../../lib/queries";
import { useDrawerState, useUrlState } from "../../lib/url-state";
import { Card, CardHeader, CoverageChip, DimensionTile, ErrorState, FindingCard, GradeBadge, LoadingState, TrendIndicator } from "../../ui";
import { ImpactEffortMatrix } from "./Matrix";
import { MiniMap } from "./MiniMap";
import { Tour } from "./Tour";

type SummaryRef = { kind: string; id: string };

/**
 * Ebene 1 (FE-02, Abschnitt 29): answers in five seconds "Wie steht es? Wird es besser? Was ist das größte Risiko?
 * Was tun wir?" – hero, six dimension tiles and the top 5 fit on 1440×900 without scrolling.
 */
export default function OverviewPage() {
  const { t } = useTranslation("overview");
  const ctx = useAnalysisCtx();
  const { data, isLoading, error, refetch } = useOverview(ctx.analysisId);
  const drawer = useDrawerState();
  const [{ dim }, setUrl] = useUrlState(["dim"] as const);
  if (isLoading) return <LoadingState rows={4} />;
  if (error || !data) return <ErrorState error={error} onRetry={() => void refetch()} />;
  const base = `/projects/${ctx.projectId}/a/${ctx.analysisId}`;

  const openRef = (ref: SummaryRef) => {
    if (ref.kind === "finding") drawer.openFinding(ref.id);
    else if (ref.kind === "entity") drawer.openEntity(ref.id);
    else if (ref.kind === "dimension") setUrl({ dim: ref.id }, { replace: true });
  };

  return (
    <div className="space-y-4">
      <Hero data={data} base={base} onRef={openRef} />

      <section aria-label={t("dimensions")} className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        {data.dimensions.map((d) => (
          <DimensionCard key={d.dimension} score={d} open={dim === d.dimension} onToggle={() => setUrl({ dim: dim === d.dimension ? null : d.dimension }, { replace: true })} base={base} />
        ))}
      </section>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <Card className="lg:col-span-2" data-tour="fix-first">
          <CardHeader
            title={t("fixFirst")}
            subtitle={t("fixFirstHint")}
            actions={
              <Link to="findings" className="text-small font-semibold text-link hover:underline">
                {t("allFindings")}
              </Link>
            }
          />
          {data.topFindings.length ? (
            <div className="space-y-2">
              {data.topFindings.slice(0, 5).map((finding) => (
                <FindingCard key={finding.fingerprint} finding={finding} onOpen={drawer.openFinding} active={drawer.finding === finding.fingerprint} />
              ))}
            </div>
          ) : (
            <p className="text-small text-fg-secondary">{t("noFindings")}</p>
          )}
        </Card>
        <div className="space-y-4">
          <PlanTeaser teaser={data.planTeaser} />
          <SinceLast data={data} base={base} />
        </div>
      </div>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <MiniMap analysisId={ctx.analysisId} viewKey={data.miniMapViewKey} />
        <Card className="lg:col-span-2">
          <CardHeader title={t("matrix.title")} subtitle={t("matrix.subtitle")} />
          <ImpactEffortMatrix points={data.planTeaser.matrix} />
        </Card>
      </div>

      <Tour base={base} projectId={ctx.projectId} />
    </div>
  );
}

function Hero({ data, base, onRef }: { data: OverviewView; base: string; onRef: (ref: SummaryRef) => void }) {
  const { t } = useTranslation("overview");
  const { hero } = data;
  return (
    <Card className="flex flex-col gap-5 md:flex-row md:items-center" data-tour="grade">
      <GradeBadge grade={hero.overall.grade} size="xl" capped={hero.overall.capped} />
      <div className="min-w-0 flex-1 space-y-2">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-h1 text-fg">{hero.gradeLabel}</h1>
          <TrendIndicator delta={hero.overall.trend?.deltaScore} direction={hero.overall.trend?.direction} withinNoise={hero.overall.trend?.withinNoise} />
          <span className="text-caption text-fg-secondary">{t("score", { score: formatNumber(hero.overall.score, 0) })}</span>
        </div>
        {hero.overall.capped ? (
          <p className="text-caption text-warning-text">
            {t("common:grade.capped")}
            {hero.overall.capReason ? `: ${hero.overall.capReason}` : ""}
          </p>
        ) : null}
        <p className="text-body font-semibold text-fg">{hero.overall.verdict}</p>
        <ul className="space-y-0.5" aria-label={t("summary")}>
          {hero.managementSummary.sentences.map((sentence, i) => (
            <li key={i} className="text-small text-fg-secondary">
              {sentence.text}{" "}
              {(sentence.refs as SummaryRef[]).map((ref, j) =>
                ref.kind === "view" ? (
                  <Link key={j} to={`${base}/${ref.id.replace(/^view\./, "").split(".")[0] ?? ""}`} className="text-caption text-link hover:underline">
                    [{j + 1}]
                  </Link>
                ) : (
                  <button key={j} type="button" onClick={() => onRef(ref)} className="text-caption text-link hover:underline" aria-label={t("refLabel", { kind: t(`refKind.${ref.kind}`, { defaultValue: ref.kind }), id: ref.id })}>
                    [{j + 1}]
                  </button>
                ),
              )}
            </li>
          ))}
        </ul>
        <div className="flex flex-wrap items-center gap-3 text-caption text-fg-secondary">
          <span>
            {t("common:topbar.commit")} <code className="font-mono">{shortSha(hero.commitSha)}</code> · {formatDate(hero.commitDate)}
          </span>
          <CoverageChip importRate={hero.coverage.importResolutionRate} gaps={hero.coverage.gaps?.length ?? 0} />
          {hero.coverage.missingRepos?.length ? <span className="text-warning-text">{t("missingRepos", { repos: hero.coverage.missingRepos.join(", ") })}</span> : null}
        </div>
      </div>
    </Card>
  );
}

function DimensionCard({ score, open, onToggle, base }: { score: DimensionScore; open: boolean; onToggle: () => void; base: string }) {
  const { t } = useTranslation("overview");
  const drawer = useDrawerState();
  const subs = (score.subRatings ?? []) as Schemas["SubRating"][];
  const contributors = [...new Set(subs.flatMap((s) => s.contributors))].slice(0, 3);
  return (
    <div className={cn("flex flex-col", open && "col-span-2 md:col-span-3 xl:col-span-2")}>
      <DimensionTile score={score} onOpen={onToggle} />
      <button type="button" onClick={onToggle} aria-expanded={open} className="mt-1 inline-flex items-center gap-1 self-start text-caption text-link hover:underline">
        {open ? <ChevronUp aria-hidden className="size-3.5" /> : <ChevronDown aria-hidden className="size-3.5" />}
        {open ? t("less") : t("more")}
      </button>
      {open ? (
        <div className="mt-2 space-y-2 rounded-md border border-border p-3 text-small">
          {subs.length ? (
            <table className="w-full text-caption">
              <thead>
                <tr className="text-left text-fg-secondary">
                  <th className="font-normal">{t("sub.metric")}</th>
                  <th className="text-right font-normal">{t("sub.value")}</th>
                  <th className="text-right font-normal">{t("sub.weight")}</th>
                </tr>
              </thead>
              <tbody>
                {subs.map((s) => (
                  <tr key={s.metricId} className="text-fg">
                    <td className="font-mono">{s.metricId}</td>
                    <td className="text-right tabular-nums">{formatNumber(s.value, 2)}</td>
                    <td className="text-right tabular-nums">{formatNumber(s.weight, 2)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          ) : (
            <p className="text-caption text-fg-secondary">{t("sub.none")}</p>
          )}
          {contributors.length ? (
            <div>
              <p className="text-caption text-fg-secondary">{t("contributors")}</p>
              <ul className="mt-1 space-y-0.5">
                {contributors.map((c) => (
                  <li key={c}>
                    <button type="button" onClick={() => drawer.openEntity(c)} className="truncate font-mono text-caption text-link hover:underline">
                      {c}
                    </button>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
          <Link to={`${base}/findings?dimension=${score.dimension}`} className="inline-block text-caption font-semibold text-link hover:underline">
            {t("toDimension")}
          </Link>
        </div>
      ) : null}
    </div>
  );
}

function PlanTeaser({ teaser }: { teaser: OverviewView["planTeaser"] }) {
  const { t } = useTranslation("overview");
  return (
    <Card>
      <CardHeader
        title={t("plan")}
        actions={
          <Link to="plan" className="text-small font-semibold text-link hover:underline">
            {t("toPlan")}
          </Link>
        }
      />
      {teaser.measureCount ? (
        <div className="flex items-center gap-3">
          <GradeBadge grade={teaser.fromGrade} size="sm" />
          <span aria-hidden className="text-fg-secondary">
            →
          </span>
          <GradeBadge grade={teaser.toGrade} size="sm" />
          <p className="text-body text-fg">{teaser.statement}</p>
        </div>
      ) : (
        <p className="text-body text-fg-secondary">{t("noPlan")}</p>
      )}
      <p className="mt-2 text-caption text-fg-secondary">{t("measures", { count: teaser.measureCount })}</p>
    </Card>
  );
}

function SinceLast({ data, base }: { data: OverviewView; base: string }) {
  const { t } = useTranslation("overview");
  const since = data.sinceLast;
  const drift = data.driftTeaser;
  return (
    <Card>
      <CardHeader title={t("since.title")} />
      {since ? (
        <p className="text-small text-fg">
          {t("since.counts", { added: since.new, resolved: since.resolved })}{" "}
          <Link to={`/projects/${base.split("/")[2] ?? ""}/compare?base=${since.previousAnalysisId}&head=${base.split("/")[4] ?? ""}`} className="text-link hover:underline">
            {t("since.compare")}
          </Link>
        </p>
      ) : (
        <p className="text-small text-fg-secondary">{t("since.first")}</p>
      )}
      {drift ? (
        <p className="mt-2 text-small text-fg">
          {drift.bad ? t("drift.bad", { count: drift.bad, since: drift.sinceLabel }) : t("drift.none", { since: drift.sinceLabel })}{" "}
          <Link to={`${base}/timeline`} className="text-link hover:underline">
            {t("drift.open")}
          </Link>
        </p>
      ) : null}
    </Card>
  );
}
