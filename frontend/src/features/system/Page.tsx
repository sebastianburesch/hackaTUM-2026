import { ArrowRight } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { useAnalysisCtx } from "../../app/analysis-context";
import type { Schemas } from "../../lib/api";
import { cn } from "../../lib/cn";
import { formatNumber } from "../../lib/format";
import { useView } from "../../lib/queries";
import { useDrawerState, useUrlState } from "../../lib/url-state";
import { Badge, Card, CardHeader, EmptyState, ErrorState, FindingCard, GradeBadge, LoadingState, PageHeader } from "../../ui";

type SystemView = Schemas["SystemView"];
type Connection = Schemas["SystemConnection"];
type Repo = Schemas["SystemRepo"];

const KIND_STROKE: Record<string, string> = {
  http: "stroke-graph-contract",
  library: "stroke-chart-2",
  messaging: "stroke-chart-3",
  proto: "stroke-chart-4",
  infra: "stroke-chart-5",
  cochange: "stroke-chart-6",
};

export const connectionId = (c: Connection) => `${c.kind}:${c.sourceRepo}>${c.targetRepo}`;

/** `/system` (FE-15): repos (or subsystems) as nodes with grade, connections by kind, contracts with lines, system findings. */
export default function SystemPage() {
  const { t } = useTranslation("system");
  const ctx = useAnalysisCtx();
  const { data, isLoading, error, refetch } = useView<SystemView>(ctx.analysisId, "view.system", { retry: false });
  const [{ edge }, set] = useUrlState(["edge"] as const);
  if (isLoading) return <LoadingState rows={4} />;
  if (error || !data) return <ErrorState error={error} onRetry={() => void refetch()} />;
  if (!data.repos.length) return <EmptyState title={t("empty")} body={t("emptyBody")} />;
  const selected = data.connections.find((c) => connectionId(c) === edge) ?? null;
  return (
    <div className="space-y-4">
      <PageHeader title={t("title")} subtitle={data.isMonorepo ? t("subtitleMonorepo") : t("subtitle", { repos: data.repos.length, connections: data.connections.length })} />
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-3">
        <Card className="xl:col-span-2">
          <CardHeader title={t("graph.title")} subtitle={t("graph.subtitle")} />
          <SystemGraph data={data} selected={selected} onSelect={(c) => set({ edge: c ? connectionId(c) : null }, { replace: true })} />
          <Legend kinds={[...new Set(data.connections.map((c) => c.kind))]} />
        </Card>
        <RepoList repos={data.repos} />
      </div>
      {selected ? <ContractPanel connection={selected} onClose={() => set({ edge: null }, { replace: true })} /> : <p className="text-small text-fg-secondary">{t("graph.pick")}</p>}
      <SystemFindings items={data.findings} />
    </div>
  );
}

function SystemGraph({ data, selected, onSelect }: { data: SystemView; selected: Connection | null; onSelect: (c: Connection | null) => void }) {
  const { t } = useTranslation("system");
  const W = 640;
  const H = 360;
  const n = data.repos.length;
  const pos = new Map(
    data.repos.map((r, i) => [r.key, n === 1 ? { x: W / 2, y: H / 2 } : { x: W / 2 + Math.cos((2 * Math.PI * i) / n - Math.PI / 2) * (W / 2 - 110), y: H / 2 + Math.sin((2 * Math.PI * i) / n - Math.PI / 2) * (H / 2 - 60) }]),
  );
  const maxLoc = Math.max(1, ...data.repos.map((r) => r.codeLines));
  const pairs = new Map<string, number>();
  const summary = data.connections.map((c) => `${c.sourceRepo} → ${c.targetRepo}: ${t(`kind.${c.kind}`, { defaultValue: c.kind })} (${c.count})`).join("; ");
  return (
    <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-label={summary || t("graph.noConnections")} className="h-auto w-full rounded-md bg-surface-subtle">
      <defs>
        <marker id="sys-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0,0 L8,4 L0,8 z" className="fill-graph-edge" />
        </marker>
      </defs>
      {data.connections.map((c) => {
        const a = pos.get(c.sourceRepo);
        const b = pos.get(c.targetRepo);
        if (!a || !b) return null;
        const pairKey = [c.sourceRepo, c.targetRepo].sort().join("|");
        const k = pairs.get(pairKey) ?? 0;
        pairs.set(pairKey, k + 1);
        const bend = (k - 1) * 28 + 18;
        const dx = b.x - a.x;
        const dy = b.y - a.y;
        const len = Math.hypot(dx, dy) || 1;
        const cx = (a.x + b.x) / 2 - (dy / len) * bend;
        const cy = (a.y + b.y) / 2 + (dx / len) * bend;
        const isSel = selected && connectionId(selected) === connectionId(c);
        const broken = c.items.some((i) => i.status !== "ok");
        return (
          <g key={connectionId(c)} role="button" tabIndex={0} className="cursor-pointer" onClick={() => onSelect(isSel ? null : c)} onKeyDown={(e) => e.key === "Enter" && onSelect(isSel ? null : c)} aria-label={`${c.sourceRepo} → ${c.targetRepo}: ${t(`kind.${c.kind}`, { defaultValue: c.kind })} (${c.count})`}>
            <path d={`M${a.x},${a.y} Q${cx},${cy} ${b.x},${b.y}`} fill="none" strokeWidth={isSel ? 5 : 2 + Math.min(4, Math.log2(1 + c.count))} strokeDasharray={broken ? "6 4" : undefined} markerEnd="url(#sys-arrow)" className={cn(KIND_STROKE[c.kind] ?? "stroke-graph-edge", !isSel && selected && "opacity-30")} />
            <text x={cx} y={cy} textAnchor="middle" className="fill-fg text-[11px] font-semibold">
              {t(`kind.${c.kind}`, { defaultValue: c.kind })} · {c.count}
            </text>
          </g>
        );
      })}
      {data.repos.map((r) => {
        const p = pos.get(r.key);
        if (!p) return null;
        const radius = 26 + 18 * Math.sqrt(r.codeLines / maxLoc);
        return (
          <g key={r.key}>
            <circle cx={p.x} cy={p.y} r={radius} className="fill-surface stroke-graph-node" strokeWidth={2} />
            <text x={p.x} y={p.y - 2} textAnchor="middle" className="fill-fg text-[13px] font-semibold">
              {r.key}
            </text>
            <text x={p.x} y={p.y + 14} textAnchor="middle" className="fill-fg-secondary text-[10px]">
              {r.grade ? t("graph.grade", { grade: r.grade }) : r.role ?? ""}
            </text>
          </g>
        );
      })}
    </svg>
  );
}

function Legend({ kinds }: { kinds: string[] }) {
  const { t } = useTranslation("system");
  return (
    <ul className="mt-3 flex flex-wrap gap-3 text-caption text-fg-secondary">
      {kinds.map((k) => (
        <li key={k} className="inline-flex items-center gap-1">
          <svg width="20" height="6" aria-hidden>
            <line x1="0" y1="3" x2="20" y2="3" strokeWidth="3" className={KIND_STROKE[k] ?? "stroke-graph-edge"} />
          </svg>
          {t(`kind.${k}`, { defaultValue: k })}
        </li>
      ))}
      <li>{t("graph.dashed")}</li>
    </ul>
  );
}

function RepoList({ repos }: { repos: Repo[] }) {
  const { t } = useTranslation("system");
  const ctx = useAnalysisCtx();
  const drawer = useDrawerState();
  return (
    <Card>
      <CardHeader title={t("repos.title")} subtitle={t("repos.subtitle")} />
      <ul className="space-y-2">
        {repos.map((r) => (
          <li key={r.key} className="flex items-center gap-3">
            <GradeBadge grade={r.grade} size="sm" />
            <div className="min-w-0 flex-1">
              <button type="button" onClick={() => drawer.openEntity(r.entityId)} className="text-small font-semibold text-link hover:underline">
                {r.key}
              </button>
              <p className="text-caption text-fg-secondary">
                {r.role ? t(`role.${r.role}`, { defaultValue: r.role }) : ""} · {t("repos.loc", { loc: formatNumber(r.codeLines) })}
                {r.isSubsystem ? ` · ${t("repos.subsystem")}` : ""}
              </p>
            </div>
            <Link to={`/projects/${ctx.projectId}/a/${ctx.analysisId}?repo=${encodeURIComponent(r.key)}`} className="text-caption text-link hover:underline">
              {t("repos.filter")}
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  );
}

function ContractPanel({ connection, onClose }: { connection: Connection; onClose: () => void }) {
  const { t } = useTranslation("system");
  const drawer = useDrawerState();
  const span = (s: Schemas["CodeSpan"] | null) =>
    s ? (
      <button type="button" onClick={() => drawer.openEntity(`file:${s.repo ? `${s.repo}/` : ""}${s.path.replace(new RegExp(`^${s.repo}/`), "")}`)} className="truncate font-mono text-caption text-link hover:underline" title={`${s.path}:${s.startLine}`}>
        {s.repo ? `${s.repo} › ` : ""}
        {s.path.split("/").slice(-1)[0]}:{s.startLine}
      </button>
    ) : (
      <span className="text-caption text-fg-secondary">–</span>
    );
  return (
    <Card>
      <CardHeader
        title={t("contracts.title", { kind: t(`kind.${connection.kind}`, { defaultValue: connection.kind }), source: connection.sourceRepo, target: connection.targetRepo })}
        subtitle={t("contracts.subtitle", { count: connection.count })}
        actions={
          <button type="button" onClick={onClose} className="text-small text-link hover:underline">
            {t("contracts.close")}
          </button>
        }
      />
      <table className="w-full text-small">
        <thead>
          <tr className="text-left text-caption text-fg-secondary">
            <th className="font-normal">{t("contracts.label")}</th>
            <th className="font-normal">{t("contracts.source")}</th>
            <th />
            <th className="font-normal">{t("contracts.target")}</th>
            <th className="font-normal">{t("contracts.status")}</th>
          </tr>
        </thead>
        <tbody>
          {connection.items.map((item, i) => (
            <tr key={`${item.label}-${i}`} className="border-t border-border">
              <td className="py-1 font-mono text-caption">{item.label}</td>
              <td>{span(item.source)}</td>
              <td>
                <ArrowRight aria-hidden className="size-3.5 text-fg-secondary" />
              </td>
              <td>{span(item.target)}</td>
              <td>
                <Badge tone={item.status === "ok" ? "success" : "danger"}>{t(`status.${item.status}`, { defaultValue: item.status })}</Badge>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </Card>
  );
}

function SystemFindings({ items }: { items: Schemas["FindingCardData"][] }) {
  const { t } = useTranslation("system");
  const drawer = useDrawerState();
  return (
    <Card>
      <CardHeader title={t("findings.title")} subtitle={t("findings.subtitle")} />
      {items.length ? (
        <div className="space-y-2">
          {items.map((f) => (
            <FindingCard key={f.fingerprint} finding={f} onOpen={drawer.openFinding} active={drawer.finding === f.fingerprint} />
          ))}
        </div>
      ) : (
        <p className="text-small text-fg-secondary">{t("findings.none")}</p>
      )}
    </Card>
  );
}
