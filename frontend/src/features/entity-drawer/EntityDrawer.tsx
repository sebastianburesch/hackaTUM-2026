import { useQuery } from "@tanstack/react-query";
import { Suspense } from "react";
import { useTranslation } from "react-i18next";

import type { EntityDetailSection } from "../../app/contracts";
import { apiGet, type Schemas } from "../../lib/api";
import { formatNumber } from "../../lib/format";
import { useDrawerState } from "../../lib/url-state";
import { Badge, ErrorState, LoadingState } from "../../ui";

type EntityDetail = Schemas["EntityDetailOut"];

/** Minimal entity drawer (backbone version): kind, metrics, findings, neighbours. FE-12 builds the full panel. */
export default function EntityDrawer({ entityId, analysisId, sections }: { entityId: string; analysisId: string; sections: EntityDetailSection[] }) {
  const { t } = useTranslation("entity-drawer");
  const drawer = useDrawerState();
  const { data, isLoading, error } = useQuery({
    queryKey: ["entity", analysisId, entityId],
    queryFn: () => apiGet<EntityDetail>(`/analyses/${analysisId}/entities/${encodeURIComponent(entityId)}`),
    staleTime: Number.POSITIVE_INFINITY,
  });
  if (isLoading) return <LoadingState />;
  if (error || !data) return <ErrorState error={error} />;
  return (
    <div className="space-y-5">
      <div className="flex items-center gap-2">
        <Badge>{data.entity.kind}</Badge>
        <code className="truncate font-mono text-caption text-fg-secondary">{data.entity.id}</code>
      </div>
      <section>
        <h3 className="text-overline uppercase text-fg-secondary">{t("metrics")}</h3>
        <dl className="mt-2 grid grid-cols-2 gap-2">
          {data.metrics.map((row) => (
            <div key={row.metricId} className="rounded-md bg-surface-subtle p-2">
              <dt className="text-caption text-fg-secondary">{row.metricId}</dt>
              <dd className="text-h3 text-fg tabular-nums">{formatNumber(row.value, 2)}</dd>
            </div>
          ))}
        </dl>
      </section>
      <section>
        <h3 className="text-overline uppercase text-fg-secondary">{t("findings", { count: data.findingFingerprints.length })}</h3>
        <ul className="mt-2 space-y-1">
          {data.findingFingerprints.map((fp) => (
            <li key={fp}>
              <button type="button" className="font-mono text-caption text-link hover:underline" onClick={() => drawer.openFinding(fp)}>
                {fp}
              </button>
            </li>
          ))}
        </ul>
      </section>
      <p className="text-caption text-fg-secondary">{t("neighbours", { count: data.neighbours.length })}</p>
      {sections
        .filter((s) => s.appliesTo(entityId))
        .sort((a, b) => a.order - b.order)
        .map((section) => (
          <Suspense key={section.id} fallback={<LoadingState rows={1} />}>
            <section.component entityId={entityId} analysisId={analysisId} />
          </Suspense>
        ))}
    </div>
  );
}
