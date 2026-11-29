/** FE-03 secondary view: layers. */
import { useTranslation } from "react-i18next";

import { cn } from "../../lib/cn";
import { useDrawerState } from "../../lib/url-state";
import { Badge, Card, CardHeader, EmptyState } from "../../ui";
import type { LayersView } from "./api";

const shortLabel = (id: string) => id.replace(/^module:/, "");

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
                <button key={m} type="button" onClick={() => drawer.openEntity(m)} className="rounded-xs bg-chip px-2 py-0.5 text-caption text-fg transition-colors hover:bg-border">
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
            <button key={fp} type="button" onClick={() => drawer.openFinding(fp)} className="text-caption text-link link-action">
              {t("layers.violationLink", { n: i + 1 })}
            </button>
          ))}
        </div>
      ) : null}
    </Card>
  );
}
