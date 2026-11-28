import { Info, Users } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { useAnalysisCtx } from "../../app/analysis-context";
import type { FindingCardData, Schemas } from "../../lib/api";
import { cn } from "../../lib/cn";
import { formatNumber, formatPercent } from "../../lib/format";
import { useView } from "../../lib/queries";
import { useDrawerState, useUrlState } from "../../lib/url-state";
import { Badge, Card, CardHeader, DataTable, ErrorState, FindingCard, LoadingState, PageHeader, SegmentedControl, type Column } from "../../ui";

type Team = Schemas["TeamView"];
type ModuleKnowledge = Schemas["ModuleKnowledge"];
type Care = Schemas["CareView"];
type Deps = Schemas["DependenciesView"];
type Pkg = Schemas["Package"];
type Tab = "team" | "care";

const short = (id: string) => id.replace(/^[a-z]+:/, "");

/** `/team` (FE-07): knowledge & truck factor, Conway gaps (proxy), and care (style, lint, rework, dead code, outdated deps). */
export default function TeamPage() {
  const { t } = useTranslation("team");
  const ctx = useAnalysisCtx();
  const [{ tab }, set] = useUrlState(["tab"] as const);
  const current: Tab = tab === "care" ? "care" : "team";
  return (
    <div className="space-y-4">
      <PageHeader title={t("title")} subtitle={t("subtitle")} />
      <SegmentedControl<Tab> label={t("tabs")} value={current} onChange={(v) => set({ tab: v === "team" ? null : v }, { replace: true })} options={[{ value: "team", label: t("tab.team") }, { value: "care", label: t("tab.care") }]} />
      {current === "team" ? <TeamSection analysisId={ctx.analysisId} /> : <CareSection analysisId={ctx.analysisId} />}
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
      <CardHeader title={title} subtitle={hint} />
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
      <dl className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Kpi label={t("kpi.truckFactor")} value={formatNumber(data.truckFactor)} hint={t("kpi.truckFactorHint")} tone={data.truckFactor === 1 ? "danger" : undefined} />
        <Kpi label={t("kpi.risky")} value={String(data.modules.filter((m) => m.truckFactor === 1).length)} hint={t("kpi.riskyHint", { total: data.modules.length })} />
        <Kpi label={t("kpi.orphaned")} value={String(data.orphanedHotspots.length)} hint={t("kpi.orphanedHint")} />
        <Kpi label={t("kpi.congruence")} value={formatPercent(data.congruence)} hint={t("kpi.congruenceHint")} />
      </dl>
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <CardHeader title={t("map.title")} subtitle={t("map.subtitle")} />
          <KnowledgeMap modules={modules} />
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
      <Card>
        <CardHeader title={t("modules.title")} />
        <DataTable rows={modules} columns={columns} rowKey={(m) => m.moduleId} caption={t("modules.title")} onRowClick={(m) => drawer.openEntity(m.moduleId)} />
      </Card>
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

/** Module tiles, coloured by knowledge risk (truck factor 1 = highest), sized by author count. Never colour alone: TF is printed. */
function KnowledgeMap({ modules }: { modules: ModuleKnowledge[] }) {
  const { t } = useTranslation("team");
  const drawer = useDrawerState();
  if (!modules.length) return <p className="text-small text-fg-secondary">{t("none")}</p>;
  const tone = (m: ModuleKnowledge) => (m.truckFactor === 1 ? "bg-danger-bg text-danger-text border-danger-text/40" : (m.truckFactor ?? 0) <= 2 ? "bg-warning-bg text-warning-text border-warning-text/40" : "bg-success-bg text-success-text border-success-text/40");
  return (
    <ul className="grid grid-cols-2 gap-2 sm:grid-cols-3 lg:grid-cols-4" aria-label={t("map.title")}>
      {modules.map((m) => (
        <li key={m.moduleId}>
          <button type="button" onClick={() => drawer.openEntity(m.moduleId)} className={cn("w-full rounded-md border p-3 text-left", tone(m))}>
            <span className="block truncate text-small font-semibold">{short(m.moduleId)}</span>
            <span className="mt-1 flex items-center gap-2 text-caption">
              <span>{t("map.tf", { tf: formatNumber(m.truckFactor) })}</span>
              <span className="inline-flex items-center gap-0.5">
                <Users aria-hidden className="size-3" />
                {m.authors}
              </span>
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}

function CareSection({ analysisId }: { analysisId: string }) {
  const { t } = useTranslation("team");
  const drawer = useDrawerState();
  const care = useView<Care>(analysisId, "view.care", { retry: false });
  const deps = useView<Deps>(analysisId, "view.dependencies", { retry: false });
  if (care.isLoading) return <LoadingState rows={3} />;
  if (care.error || !care.data) return <ErrorState error={care.error} onRetry={() => void care.refetch()} />;
  const c = care.data;
  const pkgColumns: Column<Pkg>[] = [
    { key: "name", header: t("deps.name"), render: (p) => <span className="font-mono text-small">{p.name}</span>, sortValue: (p) => p.name },
    { key: "version", header: t("deps.version"), render: (p) => p.version ?? "–", sortValue: (p) => p.version ?? "" },
    { key: "eco", header: t("deps.ecosystem"), render: (p) => p.ecosystem, sortValue: (p) => p.ecosystem },
    { key: "direct", header: t("deps.direct"), render: (p) => (p.direct ? t("deps.yes") : t("deps.no")), sortValue: (p) => (p.direct ? 1 : 0) },
    { key: "where", header: t("deps.manifest"), render: (p) => <code className="font-mono text-caption">{`${p.manifestPath ?? "–"}${p.manifestLine ? `:${p.manifestLine}` : ""}`}</code> },
  ];
  return (
    <div className="space-y-4">
      <dl className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <Kpi label={t("care.style")} value={formatPercent(c.styleConsistency)} />
        <Kpi label={t("care.lint")} value={formatNumber(c.lintDensityPerKloc, 1)} hint={t("care.lintHint")} />
        <Kpi label={t("care.rework")} value={formatPercent(c.reworkRate)} hint={t("care.reworkHint")} />
        <Kpi label={t("care.crossModule")} value={formatPercent(c.crossModuleCommitShare)} hint={t("care.crossModuleHint")} />
        <Kpi label={t("care.outdated")} value={formatPercent(c.outdatedDependencyShare ?? deps.data?.outdatedShare ?? null)} />
        <Kpi label={t("care.majorLag")} value={formatNumber(deps.data?.meanMajorLag ?? null, 1)} hint={t("care.majorLagHint")} />
      </dl>
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <Card>
          <CardHeader title={t("care.deviations")} subtitle={t("care.deviationsHint")} />
          {c.deviations.length ? (
            <ul className="space-y-1 text-small">
              {c.deviations.slice(0, 15).map((d) => (
                <li key={d.path}>
                  <button type="button" onClick={() => drawer.openEntity(`file:${d.path}`)} className="font-mono text-caption text-link hover:underline">
                    {d.path}
                  </button>{" "}
                  <span className="text-caption text-fg-secondary">
                    {formatPercent(d.deviationShare)} · {d.reasons.join(", ")}
                  </span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-small text-fg-secondary">{t("none")}</p>
          )}
        </Card>
        <Card>
          <CardHeader title={t("care.deadCode")} subtitle={t("care.deadCodeHint")} />
          {c.deadCodeFingerprints.length ? (
            <div className="flex flex-wrap gap-2">
              {c.deadCodeFingerprints.map((fp, i) => (
                <button key={fp} type="button" onClick={() => drawer.openFinding(fp)} className="text-small text-link hover:underline">
                  {t("care.candidate", { n: i + 1 })}
                </button>
              ))}
            </div>
          ) : (
            <p className="text-small text-fg-secondary">{t("none")}</p>
          )}
        </Card>
      </div>
      <Card>
        <CardHeader title={t("deps.title")} subtitle={t("deps.subtitle", { count: deps.data?.packages.length ?? 0 })} />
        {deps.data?.packages.length ? <DataTable rows={deps.data.packages} columns={pkgColumns} rowKey={(p) => `${p.ecosystem}:${p.name}:${p.manifestPath}`} caption={t("deps.title")} /> : <p className="text-small text-fg-secondary">{t("none")}</p>}
      </Card>
    </div>
  );
}
