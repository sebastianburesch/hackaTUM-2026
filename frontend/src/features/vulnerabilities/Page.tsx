import { Database, ShieldAlert } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useAnalysisCtx } from "../../app/analysis-context";
import type { FindingCardData } from "../../lib/api";
import { formatDateTime, formatNumber, formatPercent } from "../../lib/format";
import { useView } from "../../lib/queries";
import { useDrawerState } from "../../lib/url-state";
import { Badge, Card, CardHeader, DataTable, EmptyState, ErrorState, FindingCard, LoadingState, PageHeader, SeverityIcon, ui, type Column } from "../../ui";
import { ReachabilityBadge, type SecurityView, type Vulnerability } from "./shared";

/** `/security` (FE-06): prioritised vulnerabilities with reachability, EPSS, KEV, fix; secrets, SAST, config; data snapshot. */
export default function SecurityPage() {
  const { t } = useTranslation("vulnerabilities");
  const ctx = useAnalysisCtx();
  const { data, isLoading, error, refetch } = useView<SecurityView>(ctx.analysisId, "view.security", { retry: false });
  if (isLoading) return <LoadingState rows={4} />;
  if (error || !data) return <ErrorState error={error} onRetry={() => void refetch()} />;
  const vulns = [...data.vulnerabilities].sort((a, b) => b.priority - a.priority || a.osvId.localeCompare(b.osvId));
  return (
    <div className="space-y-4">
      <PageHeader title="Vulnerabilities" subtitle={t("subtitle")} />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
        <Count label="Vulnerable packages" value={vulns.length} danger={vulns.some((v) => v.kev || v.severity === "critical")} />
        <Count label="Secrets" value={data.secrets.length} danger={data.secrets.length > 0} />
        <Count label="Code patterns" value={data.sast.length} />
        <Count label="Configuration" value={data.config.length} />
      </div>
      <Card>
        <CardHeader title={`${t("vulns.title")} (${vulns.length})`} subtitle={t("vulns.subtitle", { count: vulns.length })} />
        {vulns.length ? <VulnTable rows={vulns} /> : <EmptyState icon={<ShieldAlert aria-hidden className="size-6" />} title={t("vulns.none")} body={data.coverageNotes.length ? t("vulns.noneWithGaps") : undefined} />}
      </Card>
      <FindingGroup title={t("secrets.title")} hint={t("secrets.hint")} items={data.secrets} />
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
        <FindingGroup title={t("sast.title")} hint={t("sast.hint")} items={data.sast} />
        <FindingGroup title={t("config.title")} hint={t("config.hint")} items={data.config} />
      </div>
      <DataStatus data={data} />
    </div>
  );
}

function DataStatus({ data }: { data: SecurityView }) {
  const { t } = useTranslation("vulnerabilities");
  return (
    <Card className="flex flex-wrap items-start gap-4">
      <Database aria-hidden className="mt-0.5 size-5 text-fg-secondary" />
      <div className="min-w-0 flex-1 space-y-1 text-small">
        <p className="font-semibold text-fg">{t("data.title")}</p>
        {data.dataSnapshots.length ? (
          <ul className="space-y-0.5 text-fg-secondary">
            {data.dataSnapshots.map((s) => (
              <li key={s.id}>
                {t("data.snapshot", { source: s.source, date: formatDateTime(s.fetchedAt) })} <code className="font-mono text-caption">{s.contentHash.slice(0, 10)}</code>
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-fg-secondary">{t("data.none")}</p>
        )}
        {data.coverageNotes.map((note) => (
          <p key={note} className="text-warning-text">
            {note}
          </p>
        ))}
      </div>
    </Card>
  );
}

function VulnTable({ rows }: { rows: Vulnerability[] }) {
  const { t } = useTranslation("vulnerabilities");
  const columns: Column<Vulnerability>[] = [
    {
      key: "pkg",
      header: t("vulns.package"),
      render: (v) => (
        <span className="space-y-0.5">
          <span className="block font-mono text-small text-fg">
            {v.package}
            {v.version ? `@${v.version}` : ""}
          </span>
          <span className="block text-caption text-fg-secondary">
            {v.osvId}
            {v.aliases.length ? ` · ${v.aliases.slice(0, 2).join(", ")}` : ""}
          </span>
        </span>
      ),
      sortValue: (v) => v.package,
    },
    { key: "sev", header: t("vulns.severity"), render: (v) => <SeverityIcon severity={v.severity} withLabel />, sortValue: (v) => v.priority },
    { key: "reach", header: t("vulns.reach"), render: (v) => <ReachabilityBadge vuln={v} />, sortValue: (v) => ["declared", "imported", "symbol_reached"].indexOf(v.reachability) },
    { key: "epss", header: "EPSS", render: (v) => formatPercent(v.epss, 1), sortValue: (v) => v.epss ?? -1, align: "right" },
    { key: "cvss", header: "CVSS", render: (v) => formatNumber(v.cvss, 1), sortValue: (v) => v.cvss ?? -1, align: "right" },
    { key: "kev", header: "KEV", render: (v) => (v.kev ? <Badge tone="danger">{t("vulns.kev")}</Badge> : "–"), sortValue: (v) => (v.kev ? 1 : 0) },
    {
      key: "fix",
      header: t("vulns.fix"),
      render: (v) => (v.fixedVersions.length ? <span className="text-small">{t("vulns.upgrade", { version: v.fixedVersions[0] })}</span> : <span className="text-caption text-fg-secondary">{t("vulns.noFix")}</span>),
    },
    {
      key: "where",
      header: t("vulns.manifest"),
      render: (v) => (v.manifest ? <code className="font-mono text-caption">{`${v.manifest.path}:${v.manifest.startLine}`}</code> : "–"),
    },
  ];
  return <DataTable rows={rows} columns={columns} rowKey={(v) => `${v.osvId}:${v.package}`} caption={t("vulns.title")} defaultSort={{ key: "sev", dir: "desc" }} />;
}

const PAGE_SIZE = 5;

function Count({ label, value, danger }: { label: string; value: number; danger?: boolean }) {
  return (
    <Card className="p-4">
      <p className="text-overline uppercase text-fg-secondary">{label}</p>
      <p className={danger ? "mt-1 text-kpi tabular-nums text-danger-text" : "mt-1 text-kpi tabular-nums text-fg"}>{formatNumber(value)}</p>
    </Card>
  );
}

function FindingGroup({ title, hint, items }: { title: string; hint: string; items: FindingCardData[] }) {
  const { t } = useTranslation("vulnerabilities");
  const drawer = useDrawerState();
  const [page, setPage] = useState(0);
  const pages = Math.max(1, Math.ceil(items.length / PAGE_SIZE));
  const current = Math.min(page, pages - 1);
  const visible = items.slice(current * PAGE_SIZE, (current + 1) * PAGE_SIZE);
  return (
    <Card>
      <CardHeader title={title} subtitle={hint} actions={<Badge tone={items.length ? "warning" : "success"}>{items.length} {items.length === 1 ? "finding" : "findings"}</Badge>} />
      {items.length ? (
        <div className="space-y-2">
          {pages > 1 ? <ui.Pagination page={current} pages={pages} onPage={setPage} /> : null}
          {visible.map((f) => (
            <FindingCard key={f.fingerprint} finding={f} onOpen={drawer.openFinding} active={drawer.finding === f.fingerprint} />
          ))}
        </div>
      ) : (
        <p className="text-small text-fg-secondary">{t("noneFound")}</p>
      )}
    </Card>
  );
}
