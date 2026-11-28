/** FE-03 secondary views: DSM, layers and "Bereiche" (architecture as answers instead of a hairball) [POC]. */
import { RefreshCcw } from "lucide-react";
import { useTranslation } from "react-i18next";

import { cn } from "../../lib/cn";
import { formatNumber } from "../../lib/format";
import { useDrawerState } from "../../lib/url-state";
import { Badge, Card, CardHeader, EmptyState, FindingCard } from "../../ui";
import type { Dsm, InsightsView, LayersView } from "./api";

const shortLabel = (id: string) => id.replace(/^module:/, "");

export function DsmPanel({ dsm }: { dsm: Dsm }) {
  const { t } = useTranslation("architecture");
  const drawer = useDrawerState();
  if (!dsm.entities.length) return <EmptyState title={t("dsm.empty")} />;
  const cell = new Map(dsm.cells.map((c) => [`${c.row}:${c.col}`, c]));
  const maxW = Math.max(1, ...dsm.cells.map((c) => c.weight));
  return (
    <Card>
      <CardHeader title={t("dsm.title")} subtitle={t("dsm.legend")} />
      <div className="overflow-auto">
        <table className="border-collapse text-caption" aria-label={t("dsm.title")}>
          <thead>
            <tr>
              <th />
              {dsm.labels.map((label, i) => (
                <th key={i} scope="col" className="h-24 w-7 align-bottom font-normal text-fg-secondary">
                  <span className="inline-block origin-bottom-left translate-x-3 -rotate-60 whitespace-nowrap">{label}</span>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {dsm.labels.map((label, r) => (
              <tr key={r}>
                <th scope="row" className="pr-2 text-right font-normal whitespace-nowrap">
                  <button type="button" className="text-link hover:underline" onClick={() => drawer.openEntity(dsm.entities[r] ?? "")}>
                    {label}
                  </button>
                </th>
                {dsm.labels.map((_, c) => {
                  const v = cell.get(`${r}:${c}`);
                  const kind = v?.kind;
                  return (
                    <td
                      key={c}
                      title={v ? `${label} → ${dsm.labels[c] ?? ""}: ${formatNumber(v.weight, 0)} (${t(`dsm.kind.${kind ?? "forward"}`)})` : undefined}
                      className={cn(
                        "size-7 border border-border text-center tabular-nums",
                        r === c && "bg-chip",
                        kind === "forward" && "bg-info-bg text-info-text",
                        kind === "backward" && "bg-warning-bg text-warning-text",
                        kind === "cycle" && "bg-danger-bg font-semibold text-danger-text",
                      )}
                      style={v && kind === "forward" ? { opacity: 0.45 + 0.55 * (v.weight / maxW) } : undefined}
                    >
                      {v ? formatNumber(v.weight, 0) : ""}
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="mt-3 flex flex-wrap gap-2 text-caption">
        <Badge tone="info">{t("dsm.kind.forward")}</Badge>
        <Badge tone="warning">{t("dsm.kind.backward")}</Badge>
        <Badge tone="danger">{t("dsm.kind.cycle")}</Badge>
        <span className="text-fg-secondary">{t("dsm.ordering", { ordering: dsm.ordering })}</span>
      </div>
    </Card>
  );
}

export function LayersPanel({ layers }: { layers: LayersView }) {
  const { t } = useTranslation("architecture");
  const drawer = useDrawerState();
  if (!layers.layers.length) return <EmptyState title={t("layers.empty")} body={t("layers.emptyBody")} />;
  return (
    <Card>
      <CardHeader title={t("layers.title")} subtitle={t("layers.subtitle", { count: layers.violationFindingFingerprints.length })} />
      <ol className="space-y-2">
        {layers.layers.map((band) => (
          <li key={band.layer} className={cn("rounded-md border p-3", band.violationsOut ? "border-danger-text/40" : "border-border")}>
            <div className="flex flex-wrap items-center justify-between gap-2">
              <p className="text-small font-semibold text-fg">{t(`layer.${band.layer}`, { defaultValue: band.layer })}</p>
              <span className="text-caption text-fg-secondary">
                {t("layers.files", { count: band.fileCount })}
                {band.violationsOut ? <Badge tone="danger" className="ml-2">{t("layers.violations", { count: band.violationsOut })}</Badge> : null}
              </span>
            </div>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {band.modules.map((m) => (
                <button key={m} type="button" onClick={() => drawer.openEntity(m)} className="rounded-xs bg-chip px-2 py-0.5 text-caption text-fg hover:underline">
                  {shortLabel(m)}
                </button>
              ))}
            </div>
          </li>
        ))}
      </ol>
      {layers.violationFindingFingerprints.length ? (
        <div className="mt-3 flex flex-wrap gap-2">
          {layers.violationFindingFingerprints.map((fp, i) => (
            <button key={fp} type="button" onClick={() => drawer.openFinding(fp)} className="text-caption text-link hover:underline">
              {t("layers.violationLink", { n: i + 1 })}
            </button>
          ))}
        </div>
      ) : null}
    </Card>
  );
}

export function InsightsPanel({ insights }: { insights: InsightsView }) {
  const { t } = useTranslation("architecture");
  const drawer = useDrawerState();
  const modules = [...new Set(insights.areaMatrix.flatMap((c) => [c.source, c.target]))].sort();
  const cell = new Map(insights.areaMatrix.map((c) => [`${c.source}|${c.target}`, c]));
  const metricKeys = [...new Set(insights.heaviestModules.flatMap((m) => Object.keys(m.values ?? {})))];
  return (
    <div className="grid grid-cols-1 gap-4 xl:grid-cols-2">
      <Card>
        <CardHeader title={t("insights.attention")} subtitle={t("insights.attentionHint")} />
        {insights.attention.length ? (
          <div className="space-y-2">
            {insights.attention.map((f) => (
              <FindingCard key={f.fingerprint} finding={f} onOpen={drawer.openFinding} active={drawer.finding === f.fingerprint} />
            ))}
          </div>
        ) : (
          <p className="text-small text-fg-secondary">{t("insights.none")}</p>
        )}
      </Card>
      <Card>
        <CardHeader title={t("insights.cycles")} subtitle={t("insights.cyclesHint")} />
        {insights.cycles.length ? (
          <ul className="space-y-2">
            {insights.cycles.map((c, i) => (
              <li key={i} className="flex flex-wrap items-center gap-2 text-small">
                <RefreshCcw aria-hidden className="size-4 text-graph-cycle" />
                <span className="text-fg">{c.members.map(shortLabel).join(" ⇄ ")}</span>
                <Badge tone={c.isRuntime ? "danger" : "neutral"}>{c.isRuntime ? t("insights.runtime") : t("insights.typeOnly")}</Badge>
                {c.findingFingerprint ? (
                  <button type="button" onClick={() => drawer.openFinding(c.findingFingerprint ?? "")} className="text-caption text-link hover:underline">
                    {t("insights.details")}
                  </button>
                ) : null}
              </li>
            ))}
          </ul>
        ) : (
          <p className="text-small text-fg-secondary">{t("insights.noCycles")}</p>
        )}
      </Card>
      <Card>
        <CardHeader title={t("insights.heaviest")} />
        <table className="w-full text-small">
          <thead>
            <tr className="text-left text-caption text-fg-secondary">
              <th className="font-normal">{t("insights.module")}</th>
              {metricKeys.map((k) => (
                <th key={k} className="text-right font-normal">
                  {t(`metric.${k}`, { defaultValue: k })}
                </th>
              ))}
              <th className="text-right font-normal">{t("insights.findings")}</th>
            </tr>
          </thead>
          <tbody>
            {insights.heaviestModules.map((m) => (
              <tr key={m.entityId} className="border-t border-border">
                <td>
                  <button type="button" onClick={() => drawer.openEntity(m.entityId)} className="text-link hover:underline">
                    {m.label}
                  </button>
                </td>
                {metricKeys.map((k) => (
                  <td key={k} className="text-right tabular-nums">
                    {formatNumber(m.values?.[k] ?? null)}
                  </td>
                ))}
                <td className="text-right tabular-nums">{m.findingFingerprints.length}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </Card>
      <Card>
        <CardHeader title={t("insights.areas")} subtitle={t("insights.areasHint")} />
        {modules.length ? (
          <div className="overflow-auto">
            <table className="border-collapse text-caption" aria-label={t("insights.areas")}>
              <thead>
                <tr>
                  <th />
                  {modules.map((m) => (
                    <th key={m} scope="col" className="px-1 font-normal text-fg-secondary">
                      {shortLabel(m)}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {modules.map((r) => (
                  <tr key={r}>
                    <th scope="row" className="pr-2 text-right font-normal text-fg-secondary">
                      {shortLabel(r)}
                    </th>
                    {modules.map((c) => {
                      const v = cell.get(`${r}|${c}`);
                      return (
                        <td
                          key={c}
                          className={cn(
                            "size-7 border border-border text-center tabular-nums",
                            v && "bg-info-bg text-info-text",
                            v?.inCycle && "bg-danger-bg font-semibold text-danger-text",
                            v?.isViolation && "bg-warning-bg font-semibold text-warning-text",
                          )}
                          title={v ? `${shortLabel(r)} → ${shortLabel(c)}${v.inCycle ? ` · ${t("edge.cycle")}` : ""}${v.isViolation ? ` · ${t("edge.violation")}` : ""}` : undefined}
                        >
                          {v ? formatNumber(v.weight) : ""}
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p className="text-small text-fg-secondary">{t("insights.none")}</p>
        )}
      </Card>
    </div>
  );
}
