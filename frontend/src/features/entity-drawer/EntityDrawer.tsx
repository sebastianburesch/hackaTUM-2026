import { useQuery } from "@tanstack/react-query";
import { ArrowDownLeft, ArrowUpRight, Info, Network } from "lucide-react";
import { Suspense } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { useOptionalAnalysisCtx } from "../../app/analysis-context";
import type { EntityDetailSection } from "../../app/contracts";
import { apiGet, type Schemas } from "../../lib/api";
import { formatNumber, formatPercent } from "../../lib/format";
import { useFindings } from "../../lib/queries";
import { useDrawerState } from "../../lib/url-state";
import { Badge, Button, ErrorState, LoadingState, WhyPopover } from "../../ui";

type EntityDetail = Schemas["EntityDetailOut"];
type Neighbour = EntityDetail["neighbours"][number];

const short = (id: string) => id.replace(/^[a-z]+:/, "");

/**
 * Entity drawer (FE-12) [POC: NodePage]: metrics with explanation, attributes, in/out dependencies with evidence,
 * children, co-change partners, findings, raw data, "Im Graph zeigen" and module sections (e.g. impact, FE-14).
 */
export default function EntityDrawer({ entityId, analysisId, sections }: { entityId: string; analysisId: string; sections: EntityDetailSection[] }) {
  const { t } = useTranslation("entity-drawer");
  const ctx = useOptionalAnalysisCtx();
  const drawer = useDrawerState();
  const { data, isLoading, error } = useQuery({
    queryKey: ["entity", analysisId, entityId],
    queryFn: () => apiGet<EntityDetail>(`/analyses/${analysisId}/entities/${encodeURIComponent(entityId)}`),
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });
  const findings = useFindings(analysisId, { limit: 500 });
  if (isLoading) return <LoadingState />;
  if (error || !data) return <ErrorState error={error} />;
  const titles = new Map((findings.data?.items ?? []).map((f) => [f.fingerprint, f]));
  const outgoing = data.neighbours.filter((n) => n.direction === "out");
  const incoming = data.neighbours.filter((n) => n.direction === "in");
  const attributes = Object.entries(data.entity.attributes ?? {});
  const base = ctx ? `/projects/${ctx.projectId}/a/${ctx.analysisId}` : null;

  return (
    <div className="space-y-6">
      <div className="space-y-1">
        <div className="flex flex-wrap items-center gap-2">
          <Badge>{t(`kind.${data.entity.kind}`, { defaultValue: data.entity.kind })}</Badge>
          {data.entity.layer ? <Badge tone="info">{t(`layer.${data.entity.layer}`, { defaultValue: data.entity.layer })}</Badge> : null}
          {data.entity.language ? <Badge>{data.entity.language}</Badge> : null}
        </div>
        <h2 className="text-h2 text-fg">{data.entity.name}</h2>
        <code className="block truncate font-mono text-caption text-fg-secondary">{data.entity.qualifiedName ?? data.entity.id}</code>
        {data.entity.parentId ? (
          <button type="button" onClick={() => drawer.openEntity(data.entity.parentId ?? "")} className="text-caption text-link link-action">
            {t("parent", { name: short(data.entity.parentId) || t("repo") })}
          </button>
        ) : null}
      </div>

      <section>
        <h3 className="mb-2 text-overline uppercase text-fg-secondary">{t("metrics")}</h3>
        {data.metrics.length ? (
          <dl className="grid grid-cols-2 gap-2">
            {data.metrics.map((row) => (
              <div key={row.metricId} className="rounded-md bg-surface-subtle p-2">
                <dt className="flex items-center justify-between gap-1 text-caption text-fg-secondary">
                  <span className="truncate">{t(`metric.${row.metricId}`, { defaultValue: row.metricId })}</span>
                  <WhyPopover metricId={row.metricId} trigger={<Info aria-hidden className="size-3.5" />} />
                </dt>
                <dd className="text-h3 text-fg tabular-nums">{formatNumber(row.value, Number.isInteger(row.value) ? 0 : 2)}</dd>
              </div>
            ))}
          </dl>
        ) : (
          <p className="text-small text-fg-secondary">{t("noMetrics")}</p>
        )}
      </section>

      <section className="grid grid-cols-1 gap-4 sm:grid-cols-2">
        <NeighbourList title={t("outgoing", { count: outgoing.length })} icon={<ArrowUpRight aria-hidden className="size-4" />} items={outgoing} pick={(n) => n.edge.target} />
        <NeighbourList title={t("incoming", { count: incoming.length })} icon={<ArrowDownLeft aria-hidden className="size-4" />} items={incoming} pick={(n) => n.edge.source} />
      </section>

      {data.cochangePartners.length ? (
        <section>
          <h3 className="mb-2 text-overline uppercase text-fg-secondary">{t("cochange")}</h3>
          <ul className="space-y-0.5 text-small">
            {data.cochangePartners.slice(0, 10).map(([id, p]) => (
              <li key={id} className="flex items-center gap-2">
                <button type="button" onClick={() => drawer.openEntity(id)} className="min-w-0 flex-1 truncate text-left font-mono text-caption text-link link-action">
                  {short(id)}
                </button>
                <span className="text-caption text-fg-secondary tabular-nums">{formatPercent(p)}</span>
              </li>
            ))}
          </ul>
        </section>
      ) : null}

      <section>
        <h3 className="mb-2 text-overline uppercase text-fg-secondary">{t("findings", { count: data.findingFingerprints.length })}</h3>
        <ul className="space-y-1">
          {data.findingFingerprints.map((fp) => (
            <li key={fp}>
              <button type="button" className="text-left text-small text-link link-action" onClick={() => drawer.openFinding(fp)}>
                {titles.get(fp)?.title ?? fp}
              </button>
              {titles.get(fp) ? <span className="ml-2 text-caption text-fg-secondary">{titles.get(fp)?.ruleId}</span> : null}
            </li>
          ))}
        </ul>
      </section>

      {data.children.length ? (
        <section>
          <h3 className="mb-2 text-overline uppercase text-fg-secondary">{t("children", { count: data.children.length })}</h3>
          <div className="flex flex-wrap gap-1.5">
            {data.children.slice(0, 40).map((c) => (
              <button key={c.id} type="button" onClick={() => drawer.openEntity(c.id)} className="rounded-xs bg-chip px-2 py-0.5 text-caption text-fg transition-colors hover:bg-border">
                {c.name}
              </button>
            ))}
          </div>
        </section>
      ) : null}

      {sections
        .filter((s) => s.appliesTo(entityId))
        .sort((a, b) => a.order - b.order)
        .map((section) => (
          <Suspense key={section.id} fallback={<LoadingState rows={1} />}>
            <section.component entityId={entityId} analysisId={analysisId} />
          </Suspense>
        ))}

      {attributes.length ? (
        <details className="text-small">
          <summary className="cursor-pointer text-overline uppercase text-fg-secondary">{t("raw")}</summary>
          <table className="mt-2 w-full text-caption">
            <tbody>
              {attributes.map(([k, v]) => (
                <tr key={k} className="border-t border-border">
                  <td className="py-1 pr-2 font-mono text-fg-secondary">{k}</td>
                  <td className="py-1 text-fg">{typeof v === "object" ? JSON.stringify(v) : String(v)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </details>
      ) : null}

      {base ? (
        <div className="sticky bottom-0 -mx-5 flex gap-2 border-t border-border bg-surface px-5 py-3">
          <Link to={`${base}/architecture?focus=${encodeURIComponent(entityId)}&entity=${encodeURIComponent(entityId)}`}>
            <Button size="sm">
              <Network aria-hidden />
              {t("showInGraph")}
            </Button>
          </Link>
        </div>
      ) : null}
    </div>
  );
}

function NeighbourList({ title, icon, items, pick }: { title: string; icon: React.ReactNode; items: Neighbour[]; pick: (n: Neighbour) => string }) {
  const { t } = useTranslation("entity-drawer");
  const drawer = useDrawerState();
  return (
    <div>
      <h3 className="mb-2 flex items-center gap-1 text-overline uppercase text-fg-secondary">
        {icon}
        {title}
      </h3>
      {items.length ? (
        <ul className="space-y-1 text-small">
          {items.slice(0, 15).map((n) => {
            const id = pick(n);
            const evidence = n.edge.evidence?.[0];
            return (
              <li key={`${id}-${n.edge.id}`}>
                <button type="button" onClick={() => drawer.openEntity(id)} className="truncate text-left font-mono text-caption text-link link-action">
                  {short(id)}
                </button>
                <span className="ml-1 text-caption text-fg-secondary">
                  ×{formatNumber(n.edge.weight)}
                  {evidence ? ` · ${evidence.path.split("/").slice(-1)[0]}:${evidence.startLine}` : ""}
                </span>
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="text-caption text-fg-secondary">{t("none")}</p>
      )}
    </div>
  );
}
