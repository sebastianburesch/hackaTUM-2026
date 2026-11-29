import { Info } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { useAnalysisCtx } from "../../app/analysis-context";
import type { FindingCardData, Schemas } from "../../lib/api";
import { cn } from "../../lib/cn";
import { formatNumber, formatPercent } from "../../lib/format";
import { useView } from "../../lib/queries";
import { useDrawerState } from "../../lib/url-state";
import { Badge, Card, CardHeader, DataTable, ErrorState, FindingCard, LoadingState, PageHeader, type Column } from "../../ui";

type Team = Schemas["TeamView"];
type ModuleKnowledge = Schemas["ModuleKnowledge"];

const short = (id: string) => id.replace(/^[a-z]+:/, "");

/** `/team` (FE-07): knowledge distribution, key-developer dependency and team–architecture misalignment (proxy). */
export default function TeamPage() {
  const { t } = useTranslation("team");
  const ctx = useAnalysisCtx();
  return (
    <div className="space-y-4">
      <PageHeader title={t("title")} subtitle={t("subtitle")} />
      <TeamSection analysisId={ctx.analysisId} />
    </div>
  );
}

function Kpi({ label, value, hint, tone }: { label: string; value: string; hint?: ReactNode; tone?: "danger" }) {
  return (
    <div className={cn("rounded-md p-3", tone === "danger" ? "bg-danger-bg" : "bg-surface-subtle")}>
      <dt className="text-caption text-fg-secondary">{label}</dt>
      <dd className={cn("text-kpi tabular-nums", tone === "danger" ? "text-danger-text" : "text-fg")}>{value}</dd>
      {hint ? <p className="mt-1 text-caption text-fg-secondary">{hint}</p> : null}
    </div>
  );
}

function Findings({ title, hint, items }: { title: string; hint?: string; items: FindingCardData[] }) {
  const { t } = useTranslation("team");
  const drawer = useDrawerState();
  return (
    <Card>
      <CardHeader title={`${title} (${items.length})`} subtitle={hint} />
      {items.length ? (
        <div className="space-y-2">
          {items.map((f) => (
            <FindingCard key={f.fingerprint} finding={f} onOpen={drawer.openFinding} active={drawer.finding === f.fingerprint} />
          ))}
        </div>
      ) : (
        <p className="text-small text-fg-secondary">{t("none")}</p>
      )}
    </Card>
  );
}

function TeamSection({ analysisId }: { analysisId: string }) {
  const { t } = useTranslation("team");
  const drawer = useDrawerState();
  const { data, isLoading, error, refetch } = useView<Team>(analysisId, "view.team", { retry: false });
  if (isLoading) return <LoadingState rows={3} />;
  if (error || !data) return <ErrorState error={error} onRetry={() => void refetch()} />;
  const modules = [...data.modules].sort((a, b) => (a.truckFactor ?? 99) - (b.truckFactor ?? 99) || (b.knowledgeLossShare ?? 0) - (a.knowledgeLossShare ?? 0));
  const columns: Column<ModuleKnowledge>[] = [
    { key: "module", header: t("modules.module"), render: (m) => <span className="text-link">{short(m.moduleId)}</span>, sortValue: (m) => m.moduleId },
    {
      key: "tf",
      header: t("modules.truckFactor"),
      render: (m) => (m.truckFactor === 1 ? <Badge tone="danger">1</Badge> : formatNumber(m.truckFactor)),
      sortValue: (m) => m.truckFactor ?? 99,
      align: "right",
    },
    { key: "authors", header: t("modules.authors"), render: (m) => m.authors, sortValue: (m) => m.authors, align: "right" },
    { key: "top", header: t("modules.topShare"), render: (m) => formatPercent(m.topAuthorShare), sortValue: (m) => m.topAuthorShare ?? -1, align: "right" },
    { key: "loss", header: t("modules.loss"), render: (m) => formatPercent(m.knowledgeLossShare), sortValue: (m) => m.knowledgeLossShare ?? -1, align: "right" },
  ];
  return (
    <div className="space-y-4">
      <dl className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <Kpi label={t("kpi.truckFactor")} value={formatNumber(data.truckFactor)} hint={t("kpi.truckFactorHint")} tone={data.truckFactor === 1 ? "danger" : undefined} />
        <Kpi label={t("kpi.risky")} value={String(data.modules.filter((m) => m.truckFactor === 1).length)} hint={t("kpi.riskyHint", { total: data.modules.length })} />
        <Kpi label={t("kpi.congruence")} value={formatPercent(data.congruence)} hint={t("kpi.congruenceHint")} />
      </dl>
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <CardHeader title={t("modules.title")} subtitle={t("map.subtitle")} />
          <DataTable rows={modules} columns={columns} rowKey={(m) => m.moduleId} caption={t("modules.title")} onRowClick={(m) => drawer.openEntity(m.moduleId)} />
        </Card>
        <Card>
          <CardHeader title={t("islands.title")} subtitle={t("islands.hint")} />
          {data.knowledgeIslands.length ? (
            <ul className="space-y-1 text-small">
              {data.knowledgeIslands.map((r) => (
                <li key={r.entityId}>
                  <button type="button" onClick={() => drawer.openEntity(r.entityId)} className="truncate font-mono text-caption text-link hover:underline">
                    {r.label}
                  </button>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-small text-fg-secondary">{t("none")}</p>
          )}
        </Card>
      </div>
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Findings title={t("orphaned.title")} hint={t("orphaned.hint")} items={data.orphanedHotspots} />
        <Findings title={t("cooks.title")} hint={t("cooks.hint")} items={data.manyCooks} />
        <Findings title={t("conway.title")} hint={t("conway.hint")} items={data.conwayGaps} />
      </div>
      <p className="flex items-start gap-2 text-caption text-fg-secondary">
        <Info aria-hidden className="mt-0.5 size-4 shrink-0" />
        {data.proxyNote} {t("privacy")}
      </p>
    </div>
  );
}
