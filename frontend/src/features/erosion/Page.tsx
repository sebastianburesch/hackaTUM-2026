/**
 * Erosion (CCR-0142): places where the architecture broke – cycles, layer violations, internal-code shortcuts.
 *
 * First glance: four numbers, the most noticeable erosion already opened. Left: every erosion as a card (when it
 * appeared, how many bug fixes had to work across it, a mini life line). Right: the selected erosion in plain language
 * – three facts, its life line, where it broke, and what the numbers do and do not say. Selection lives in the URL
 * (`?object=<fingerprint>`).
 */
import { ArrowLeftRight, ChevronRight, Info, Layers, Repeat, Unlock } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { useAnalysisCtx } from "../../app/analysis-context";
import { cn } from "../../lib/cn";
import { formatDate, formatNumber } from "../../lib/format";
import { useDrawerState, useUrlState } from "../../lib/url-state";
import { Badge, Button, Card, EmptyState, ErrorState, LoadingState, PageHeader } from "../../ui";
import { birthOf, claimVars, nodeLabel, useErosionObject, useErosionReport, type ErosionObject } from "./api";
import { CommitLink, PrBadge } from "./Certificate";
import { LifeLine } from "./LifeLine";
import { EVIDENCE, factsOf, reasonOf, sideNames, timelineOf, type Evidence } from "./story";

const EVIDENCE_TONE: Record<Evidence, "danger" | "warning" | "neutral" | "outline"> = { clear: "danger", hint: "warning", numbers: "neutral", unclear: "outline" };
const KIND_ICON = { module_cycle: Repeat, file_cycle: Repeat, layer_violation: Layers, api_bypass: Unlock } as const;

const names = (obj: ErosionObject) => obj.nodes.map(nodeLabel).join(" ⇄ ");
const factor = (value: number) => formatNumber(value, 1);

export default function ErosionPage() {
  const { t } = useTranslation("erosion");
  const ctx = useAnalysisCtx();
  const { data, isLoading, error, refetch } = useErosionReport(ctx.analysisId);
  const [{ object }, setUrl] = useUrlState(["object"] as const);

  if (isLoading) return <LoadingState rows={4} />;
  if (error || !data) return <ErrorState error={error} onRetry={() => void refetch()} />;
  const selected = object ?? data.objects[0]?.fingerprint ?? null;

  return (
    <div className="space-y-4">
      <PageHeader title={t("title")} subtitle={t("subtitle")} />
      {data.mirrorMissing ? <Note>{t("mirrorMissing")}</Note> : null}
      {!data.objects.length ? (
        <EmptyState body={t("empty")} />
      ) : (
        <>
          <Summary objects={data.objects} skipped={data.skipped ?? 0} />
          <div className="grid items-start gap-4 xl:grid-cols-[minmax(20rem,26rem)_1fr]">
            <section aria-label={t("list")} className="space-y-2">
              <h2 className="text-overline uppercase text-fg-secondary">{t("list")}</h2>
              {data.objects.map((o) => (
                <ErosionCard key={o.fingerprint} obj={o} headDate={ctx.analysis.commitDate} active={o.fingerprint === selected} onSelect={() => setUrl({ object: o.fingerprint }, { replace: true })} />
              ))}
              {data.skipped ? <p className="px-1 text-caption text-fg-secondary">{t("skipped", { count: data.skipped })}</p> : null}
            </section>
            {selected ? <Detail fingerprint={selected} report={data.objects} headDate={ctx.analysis.commitDate} /> : null}
          </div>
        </>
      )}
      <p className="text-caption text-fg-secondary">{t("method")}</p>
    </div>
  );
}

function Note({ children }: { children: ReactNode }) {
  return (
    <p className="flex items-start gap-2 rounded-md border border-border bg-surface-subtle p-3 text-small text-fg-secondary">
      <Info aria-hidden className="mt-0.5 size-4 shrink-0" />
      {children}
    </p>
  );
}

function Summary({ objects, skipped }: { objects: ErosionObject[]; skipped: number }) {
  const { t } = useTranslation("erosion");
  const born = objects.flatMap((o) => {
    const commit = birthOf(o)?.commit;
    return commit ? [{ o, date: commit.date }] : [];
  });
  const oldest = born.sort((a, b) => a.date.localeCompare(b.date))[0];
  const fixes = objects.reduce((sum, o) => sum + (o.cost?.boundaryFixesAfter ?? 0), 0);
  const notable = objects.filter((o) => o.claim === "strong" || o.claim === "moderate").length;
  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      <Kpi label={t("summary.found")} value={formatNumber(objects.length + skipped)} hint={skipped ? t("summary.foundHint", { count: skipped }) : undefined} />
      <Kpi label={t("summary.oldest")} value={oldest ? formatDate(oldest.date) : "–"} hint={oldest ? t("summary.oldestHint", { names: names(oldest.o) }) : undefined} />
      <Kpi label={t("summary.fixes")} value={formatNumber(fixes)} hint={t("summary.fixesHint")} />
      <Kpi label={t("summary.notable")} value={formatNumber(notable)} hint={t("summary.notableHint")} tone={notable ? "text-danger-text" : undefined} />
    </div>
  );
}

function Kpi({ label, value, hint, tone }: { label: string; value: string; hint?: string; tone?: string }) {
  return (
    <Card className="p-4">
      <p className="text-overline uppercase text-fg-secondary">{label}</p>
      <p className={cn("mt-1 text-kpi tabular-nums text-fg", tone)}>{value}</p>
      {hint ? (
        <p className="mt-0.5 truncate text-caption text-fg-secondary" title={hint}>
          {hint}
        </p>
      ) : null}
    </Card>
  );
}

function ErosionCard({ obj, headDate, active, onSelect }: { obj: ErosionObject; headDate: string | null; active: boolean; onSelect: () => void }) {
  const { t } = useTranslation("erosion");
  const facts = factsOf(obj);
  const timeline = timelineOf(obj, headDate);
  const Icon = KIND_ICON[obj.kind];
  const evidence = EVIDENCE[obj.claim];
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={active}
      className={cn(
        "block w-full rounded-lg border bg-surface p-3 text-left shadow-xs transition-colors hover:bg-surface-subtle",
        active ? "border-brand-700 ring-2 ring-brand-700/20" : "border-border",
      )}
    >
      <div className="flex items-start justify-between gap-2">
        <div className="min-w-0">
          <p className="flex items-center gap-1.5 text-caption text-fg-secondary">
            <Icon aria-hidden className="size-3.5" />
            {t(`kind.${obj.kind}`)}
          </p>
          <p className="truncate text-small font-semibold text-fg" title={obj.nodes.join(", ")}>
            {names(obj)}
          </p>
        </div>
        <Badge tone={EVIDENCE_TONE[evidence]}>{t(`evidence.${evidence}`)}</Badge>
      </div>
      <div className="mt-2 flex flex-wrap items-baseline gap-x-3 gap-y-0.5 text-small">
        {facts.boundaryFixes !== null ? (
          <span className="font-semibold text-fg">{t("card.fixes", { count: facts.boundaryFixes })}</span>
        ) : (
          <span className="text-fg-secondary">{t("card.noNumbers")}</span>
        )}
        {facts.rrBefore !== null && facts.rrBefore > 1 ? <span className="text-danger-text">{t("card.factor", { factor: factor(facts.rrBefore) })}</span> : null}
      </div>
      <p className="mt-0.5 text-caption text-fg-secondary">
        {facts.birth ? t("card.since", { date: formatDate(facts.birth.date) }) : facts.sinceAtLeast ? t("card.sinceAtLeast", { date: formatDate(facts.sinceAtLeast) }) : null}
      </p>
      {timeline ? (
        <div className="mt-2">
          <LifeLine timeline={timeline} size="sm" />
        </div>
      ) : null}
    </button>
  );
}

function Detail({ fingerprint, report, headDate }: { fingerprint: string; report: ErosionObject[]; headDate: string | null }) {
  const { t } = useTranslation("erosion");
  const ctx = useAnalysisCtx();
  const drawer = useDrawerState();
  const inReport = report.find((o) => o.fingerprint === fingerprint);
  const fetched = useErosionObject(ctx.analysisId, inReport ? null : fingerprint);
  const obj = inReport ?? fetched.data;
  if (!obj) return fetched.isLoading ? <LoadingState rows={3} /> : <ErrorState error={fetched.error} />;
  const facts = factsOf(obj);
  const timeline = timelineOf(obj, headDate);
  const evidence = EVIDENCE[obj.claim];

  return (
    <Card className="space-y-5">
      <header className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0 space-y-1">
          <p className="text-caption text-fg-secondary">{t(`kind.${obj.kind}`)}</p>
          <h2 className="text-h2 text-fg">{names(obj)}</h2>
          <p className="max-w-3xl text-body text-fg">{t(`claim.${obj.claim}`, claimVars(obj, t(`kindShort.${obj.kind}`)))}</p>
        </div>
        <Button variant="secondary" size="sm" onClick={() => drawer.openFinding(obj.fingerprint)}>
          {t("detail.openFinding")}
          <ChevronRight aria-hidden />
        </Button>
      </header>

      <div className="grid gap-3 md:grid-cols-3">
        <Fact label={t("fact.appeared")}>
          {facts.birth ? (
            <>
              <p className="text-h3 tabular-nums text-fg">{formatDate(facts.birth.date)}</p>
              <p className="flex flex-wrap items-center gap-2 text-caption text-fg-secondary">
                <CommitLink commit={facts.birth} />
                {facts.pr ? <PrBadge pr={facts.pr} /> : null}
              </p>
              {obj.lineage ? <p className="text-caption text-fg-secondary">{t("fact.appearedFirst")}</p> : null}
            </>
          ) : (
            <p className="text-h3 text-fg-secondary">{facts.sinceAtLeast ? t("card.sinceAtLeast", { date: formatDate(facts.sinceAtLeast) }) : t("fact.unknown")}</p>
          )}
        </Fact>
        <Fact label={t("fact.shape")}>
          {facts.grew ? (
            <>
              <p className="text-h3 text-fg">{t("fact.grew", { from: facts.grew.from, to: facts.grew.to })}</p>
              <p className="text-caption text-fg-secondary">{t("fact.grewUnit")}</p>
            </>
          ) : (
            <p className="text-h3 text-fg">{t("fact.unchanged")}</p>
          )}
        </Fact>
        <Fact label={t("fact.fixes")}>
          {facts.boundaryFixes !== null ? (
            <>
              <p className="text-h3 tabular-nums text-fg">
                {formatNumber(facts.boundaryFixes)} <span className="text-small font-normal text-fg-secondary">{t("fact.fixesOf", { count: facts.allFixes ?? 0 })}</span>
              </p>
              <p className="text-caption text-fg-secondary">
                {[facts.rrBefore !== null ? t("fact.vsBefore", { factor: factor(facts.rrBefore) }) : null, facts.rrControl !== null ? t("fact.vsControl", { factor: factor(facts.rrControl) }) : null].filter(Boolean).join(" · ") ||
                  t("fact.noComparison")}
              </p>
            </>
          ) : (
            <p className="text-h3 text-fg-secondary">{t("fact.unknown")}</p>
          )}
        </Fact>
      </div>

      <section>
        <h3 className="mb-2 text-overline uppercase text-fg-secondary">{t("timeline.title")}</h3>
        {timeline ? <LifeLine timeline={timeline} /> : <p className="text-small text-fg-secondary">{t("timeline.noBirth")}</p>}
      </section>

      <BreakDiagram obj={obj} />

      <section className="rounded-md border border-border p-3">
        <h3 className="mb-1.5 flex items-center gap-2 text-overline uppercase text-fg-secondary">
          {t("detail.evidence")}
          <Badge tone={EVIDENCE_TONE[evidence]}>{t(`evidence.${evidence}`)}</Badge>
        </h3>
        <p className="text-small text-fg">{t(`reason.${reasonOf(obj)}`)}</p>
      </section>

      {obj.cost ? (
        <details className="group">
          <summary className="cursor-pointer text-small font-semibold text-fg">{t("detail.fixes", { count: obj.fixes.length })}</summary>
          {obj.fixes.length ? (
            <ul className="mt-2 space-y-1">
              {obj.fixes.map((f) => (
                <li key={f.commit.sha} className="flex min-w-0 items-baseline gap-2 text-small">
                  <CommitLink commit={f.commit} />
                  <span className="shrink-0 tabular-nums text-caption text-fg-secondary">{formatDate(f.commit.date)}</span>
                  <span className="truncate text-fg" title={f.commit.subject}>
                    {f.commit.subject}
                  </span>
                  {f.boundary ? <Badge tone="danger">{t("detail.boundary")}</Badge> : null}
                </li>
              ))}
            </ul>
          ) : (
            <p className="mt-2 text-small text-fg-secondary">{t("detail.noFixes")}</p>
          )}
        </details>
      ) : null}
    </Card>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="space-y-1 rounded-md border border-border p-3">
      <p className="text-overline uppercase text-fg-secondary">{label}</p>
      {children}
    </div>
  );
}

/** The sides of the break as boxes joined by the break, with the number of bug fixes that had to change both. */
function BreakDiagram({ obj }: { obj: ErosionObject }) {
  const { t } = useTranslation("erosion");
  if (!obj.sides.length) return null;
  const labels = sideNames(obj);
  const crossing = obj.cost?.boundaryFixesAfter ?? null;
  return (
    <section>
      <h3 className="mb-2 text-overline uppercase text-fg-secondary">{t("break.title")}</h3>
      <div className="flex flex-wrap items-stretch gap-2">
        {obj.sides.map((paths, i) => (
          <div key={i} className="contents">
            {i > 0 ? (
              <div className="flex min-w-16 flex-col items-center justify-center px-1 text-danger-text">
                <ArrowLeftRight aria-hidden className="size-5" />
              </div>
            ) : null}
            <details className="min-w-40 flex-1 rounded-md border-2 border-border bg-surface-subtle p-3">
              <summary className="cursor-pointer list-none">
                <span className="block truncate text-small font-semibold text-fg">{labels[i] === "source" || labels[i] === "target" ? t(`break.${labels[i]}`) : labels[i]}</span>
                <span className="text-caption text-fg-secondary">{t("break.files", { count: paths.length })}</span>
              </summary>
              <ul className="mt-2 space-y-0.5 font-mono text-caption text-fg-secondary">
                {paths.map((p) => (
                  <li key={p} className="truncate" title={p}>
                    {p}
                  </li>
                ))}
              </ul>
            </details>
          </div>
        ))}
      </div>
      {crossing !== null ? (
        <p className={cn("mt-2 text-center text-small", crossing ? "font-semibold text-danger-text" : "text-fg-secondary")}>{t("break.crossing", { count: crossing })}</p>
      ) : null}
    </section>
  );
}
