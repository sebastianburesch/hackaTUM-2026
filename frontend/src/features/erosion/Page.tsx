/**
 * Erosion forensics (CCR-0142): for cycles, layer violations and API bypasses – when they first appeared, how they grew
 * and how often bug fixes had to change code on both sides since, compared with before and with comparable files.
 * The headline sentence on top; the ranking below; one object opens as detail (`?object=<fingerprint>`).
 */
import { ArrowRight, Info, X } from "lucide-react";
import { useTranslation } from "react-i18next";

import { useAnalysisCtx } from "../../app/analysis-context";
import { cn } from "../../lib/cn";
import { formatDate, formatNumber } from "../../lib/format";
import { useDrawerState, useUrlState } from "../../lib/url-state";
import { Badge, Button, Card, CardHeader, EmptyState, ErrorState, LoadingState, PageHeader, ui } from "../../ui";
import { birthOf, claimVars, nodeLabel, useErosionObject, useErosionReport, type ErosionObject } from "./api";
import { Certificate, CommitLink, PrBadge } from "./Certificate";

const LEVEL_TONE = { strong: "danger", moderate: "warning", descriptive: "neutral", unknown: "outline" } as const;

export default function ErosionPage() {
  const { t } = useTranslation("erosion");
  const ctx = useAnalysisCtx();
  const { data, isLoading, error, refetch } = useErosionReport(ctx.analysisId);
  const [{ object }, setUrl] = useUrlState(["object"] as const);

  if (isLoading) return <LoadingState rows={4} />;
  if (error || !data) return <ErrorState error={error} onRetry={() => void refetch()} />;
  const headline = data.objects.find((o) => o.fingerprint === data.headline);

  return (
    <div className="space-y-4">
      <PageHeader title={t("title")} subtitle={t("subtitle")} />
      {data.mirrorMissing ? <Note text={t("mirrorMissing")} /> : null}
      {!data.objects.length ? (
        <EmptyState body={t("empty")} />
      ) : (
        <>
          <Card>
            <p className="text-overline uppercase text-fg-secondary">{t("headline")}</p>
            {headline ? (
              <button type="button" onClick={() => setUrl({ object: headline.fingerprint })} className="mt-2 block text-left text-h3 text-fg hover:underline">
                {t(`claim.${headline.claim}`, claimVars(headline, t(`kind.${headline.kind}`)))}
              </button>
            ) : (
              <p className="mt-2 text-body text-fg-secondary">{t("noHeadline")}</p>
            )}
            <p className="mt-3 text-caption text-fg-secondary">{t("method")}</p>
          </Card>
          <Ranking objects={data.objects} selected={object} onSelect={(fp) => setUrl({ object: fp === object ? null : fp })} />
          {data.skipped ? <p className="text-caption text-fg-secondary">{t("skipped", { count: data.skipped })}</p> : null}
        </>
      )}
      {object ? <Detail fingerprint={object} report={data.objects} onClose={() => setUrl({ object: null })} /> : null}
    </div>
  );
}

function Note({ text }: { text: string }) {
  return (
    <p className="flex items-start gap-2 rounded-md border border-border bg-surface-subtle p-3 text-small text-fg-secondary">
      <Info aria-hidden className="mt-0.5 size-4 shrink-0" />
      {text}
    </p>
  );
}

function factor(value: number | null | undefined): string {
  return value === null || value === undefined ? "–" : `${formatNumber(value, 1)}×`;
}

function Ranking({ objects, selected, onSelect }: { objects: ErosionObject[]; selected: string | null; onSelect: (fp: string) => void }) {
  const { t } = useTranslation("erosion");
  return (
    <Card className="p-0">
      <ui.Table>
        <ui.TableHeader>
          <ui.TableRow>
            <ui.TableHead>{t("column.kind")}</ui.TableHead>
            <ui.TableHead>{t("column.nodes")}</ui.TableHead>
            <ui.TableHead>{t("column.birth")}</ui.TableHead>
            <ui.TableHead className="text-right">{t("column.fixes")}</ui.TableHead>
            <ui.TableHead className="text-right">{t("column.rrBefore")}</ui.TableHead>
            <ui.TableHead className="text-right">{t("column.rrControl")}</ui.TableHead>
            <ui.TableHead>{t("column.level")}</ui.TableHead>
          </ui.TableRow>
        </ui.TableHeader>
        <ui.TableBody>
          {objects.map((o) => {
            const birth = birthOf(o);
            return (
              <ui.TableRow
                key={o.fingerprint}
                onClick={() => onSelect(o.fingerprint)}
                aria-selected={selected === o.fingerprint}
                className={cn("cursor-pointer", selected === o.fingerprint && "bg-surface-subtle")}
              >
                <ui.TableCell>{t(`kind.${o.kind}`)}</ui.TableCell>
                <ui.TableCell className="max-w-64 truncate" title={o.nodes.join(", ")}>
                  {o.nodes.map(nodeLabel).join(" ⇄ ")}
                </ui.TableCell>
                <ui.TableCell>
                  {birth?.commit ? (
                    <span className="flex flex-wrap items-center gap-2" onClick={(e) => e.stopPropagation()}>
                      <span className="tabular-nums">{formatDate(birth.commit.date)}</span>
                      <CommitLink commit={birth.commit} />
                      {birth.pr ? <PrBadge pr={birth.pr} /> : null}
                    </span>
                  ) : (
                    <span className="text-fg-secondary">{o.claimParams?.date ? t("claim.unknown", { date: formatDate(String(o.claimParams.date)) }) : "–"}</span>
                  )}
                </ui.TableCell>
                <ui.TableCell className="text-right font-semibold tabular-nums">{o.cost ? formatNumber(o.cost.boundaryFixesAfter) : "–"}</ui.TableCell>
                <ui.TableCell className="text-right tabular-nums">{factor(o.cost?.rrBefore)}</ui.TableCell>
                <ui.TableCell className="text-right tabular-nums">{factor(o.cost?.rrControl)}</ui.TableCell>
                <ui.TableCell>
                  <Badge tone={LEVEL_TONE[o.claim]}>{t(`level.${o.claim}`)}</Badge>
                </ui.TableCell>
              </ui.TableRow>
            );
          })}
        </ui.TableBody>
      </ui.Table>
    </Card>
  );
}

function Detail({ fingerprint, report, onClose }: { fingerprint: string; report: ErosionObject[]; onClose: () => void }) {
  const { t } = useTranslation("erosion");
  const ctx = useAnalysisCtx();
  const drawer = useDrawerState();
  const inReport = report.find((o) => o.fingerprint === fingerprint);
  const fetched = useErosionObject(ctx.analysisId, inReport ? null : fingerprint);
  const obj = inReport ?? fetched.data;
  if (!obj) return fetched.isLoading ? <LoadingState rows={3} /> : <ErrorState error={fetched.error} />;

  return (
    <Card>
      <CardHeader
        title={`${t(`kind.${obj.kind}`)} · ${obj.nodes.map(nodeLabel).join(" ⇄ ")}`}
        subtitle={t(`claim.${obj.claim}`, claimVars(obj, t(`kind.${obj.kind}`)))}
        actions={
          <div className="flex items-center gap-2">
            <Button variant="secondary" size="sm" onClick={() => drawer.openFinding(obj.fingerprint)}>
              {t("detail.openFinding")}
            </Button>
            <Button variant="plain" size="icon" onClick={onClose} aria-label={t("detail.close")}>
              <X aria-hidden />
            </Button>
          </div>
        }
      />
      <div className="space-y-5">
        <div className="grid gap-3 md:grid-cols-2">
          <Certificate title={t("detail.firstAppeared")} data={obj.lineage ?? obj.currentForm} />
          {obj.lineage ? (
            <Certificate title={t("detail.currentShape")} data={obj.currentForm} />
          ) : (
            <div className="flex items-center rounded-md border border-dashed border-border p-3 text-small text-fg-secondary">{t("detail.sameShape")}</div>
          )}
        </div>

        {obj.growth.length ? (
          <section>
            <h4 className="mb-2 text-overline uppercase text-fg-secondary">{t("detail.growth")}</h4>
            <ol className="flex flex-wrap items-center gap-2 text-small">
              {obj.growth.map((g) => (
                <li key={g.snapshot.sha} className="flex items-center gap-2 rounded-md border border-border px-2 py-1">
                  <span className="tabular-nums text-fg-secondary">{formatDate(g.snapshot.date)}</span>
                  <span className="font-semibold">{t("detail.growthStep", { before: g.nodesBefore, after: g.nodesAfter })}</span>
                  <ArrowRight aria-hidden className="size-3.5 text-fg-secondary" />
                </li>
              ))}
            </ol>
          </section>
        ) : null}

        {obj.cost ? <Rates cost={obj.cost} /> : null}

        <section>
          <h4 className="mb-2 text-overline uppercase text-fg-secondary">{t("detail.sides")}</h4>
          <div className="grid gap-2 md:grid-cols-2 xl:grid-cols-3">
            {obj.sides.map((side, i) => (
              <ul key={i} className="rounded-md border border-border p-2 font-mono text-caption text-fg-secondary">
                {side.map((p) => (
                  <li key={p} className="truncate" title={p}>
                    {p}
                  </li>
                ))}
              </ul>
            ))}
          </div>
        </section>

        {obj.cost ? (
          <section>
            <h4 className="mb-2 text-overline uppercase text-fg-secondary">{t("detail.fixes")}</h4>
            {obj.fixes.length ? (
              <ul className="space-y-1">
                {obj.fixes.map((f) => (
                  <li key={f.commit.sha} className="flex min-w-0 items-baseline gap-2 text-small">
                    <CommitLink commit={f.commit} />
                    <span className="shrink-0 tabular-nums text-caption text-fg-secondary">{formatDate(f.commit.date)}</span>
                    <span className="truncate text-fg" title={f.commit.subject}>
                      {f.commit.subject}
                    </span>
                    {f.boundary ? <Badge tone="warning">{t("detail.boundary")}</Badge> : null}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-small text-fg-secondary">{t("detail.noFixes")}</p>
            )}
          </section>
        ) : null}
      </div>
    </Card>
  );
}

/** Before · since birth · comparable files as three bars on one scale (exposure in the tooltip). */
function Rates({ cost }: { cost: NonNullable<ErosionObject["cost"]> }) {
  const { t } = useTranslation("erosion");
  const rows = [
    { key: "before", value: cost.rateBefore, exposure: cost.exposureBefore, bar: "bg-chart-prev" },
    { key: "after", value: cost.rateAfter, exposure: cost.exposureAfter, bar: "bg-brand-700" },
    { key: "control", value: cost.rateControl, exposure: null, bar: "bg-chart-2" },
  ];
  const max = Math.max(...rows.map((r) => r.value ?? 0), 0.0001);
  return (
    <section>
      <h4 className="mb-2 text-overline uppercase text-fg-secondary">{t("detail.rates")}</h4>
      <div className="space-y-1.5">
        {rows.map((r) => (
          <div key={r.key} className="grid grid-cols-[9rem_1fr_4rem] items-center gap-3 text-small" title={r.exposure === null ? undefined : t("detail.exposure", { months: formatNumber(r.exposure, 1) })}>
            <span className="text-fg-secondary">{t(`detail.${r.key}`)}</span>
            <span className="h-2.5 rounded-full bg-track">
              {r.value !== null && r.value !== undefined ? <span className={cn("block h-full rounded-full", r.bar)} style={{ width: `${Math.max(2, (r.value / max) * 100)}%` }} /> : null}
            </span>
            <span className="text-right tabular-nums">{r.value === null || r.value === undefined ? t("detail.notAvailable") : formatNumber(r.value, 2)}</span>
          </div>
        ))}
      </div>
    </section>
  );
}
