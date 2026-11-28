/** Entity-drawer section "Wirkung" for files (FE-14): what is affected when this file changes. */
import { useTranslation } from "react-i18next";

import type { Schemas } from "../../lib/api";
import { formatPercent } from "../../lib/format";
import { useView } from "../../lib/queries";
import { useDrawerState } from "../../lib/url-state";
import { Badge, Skeleton } from "../../ui";
import { impactOf, type CompactGraph } from "./impact";

export default function ImpactSection({ entityId, analysisId }: { entityId: string; analysisId: string }) {
  const { t } = useTranslation("impact");
  const drawer = useDrawerState();
  const fg = useView<Schemas["CompactFileGraph"]>(analysisId, "view.filegraph", { retry: false });
  if (fg.isLoading) return <Skeleton className="h-24 w-full" />;
  if (!fg.data) return null;
  const impact = impactOf(fg.data as unknown as CompactGraph, entityId.replace(/^file:/, ""));
  if (!impact) return null;
  const file = (p: string, suffix?: string) => (
    <button type="button" onClick={() => drawer.openEntity(`file:${p}`)} className="truncate text-left font-mono text-caption text-link hover:underline" title={p}>
      {p.split("/").slice(-1)[0]}
      {suffix ? <span className="ml-1 text-fg-secondary">{suffix}</span> : null}
    </button>
  );
  return (
    <section aria-label={t("title")}>
      <h3 className="mb-2 text-overline uppercase text-fg-secondary">{t("title")}</h3>
      <p className="text-small text-fg">{t("summary", { dependents: impact.dependents.length, modules: impact.modules.length, tests: impact.tests.length, endpoints: impact.endpoints.length })}</p>
      <div className="mt-2 grid grid-cols-1 gap-3 sm:grid-cols-2">
        <div>
          <p className="text-caption text-fg-secondary">{t("dependents")}</p>
          <ul className="mt-1 space-y-0.5">
            {impact.dependents.slice(0, 12).map((d) => (
              <li key={d.path}>{file(d.path, t("distance", { d: d.distance }))}</li>
            ))}
            {!impact.dependents.length ? <li className="text-caption text-fg-secondary">{t("none")}</li> : null}
          </ul>
        </div>
        <div>
          <p className="text-caption text-fg-secondary">{t("cochange")}</p>
          <ul className="mt-1 space-y-0.5">
            {impact.cochange.slice(0, 8).map((c) => (
              <li key={c.path}>{file(c.path, formatPercent(c.probability))}</li>
            ))}
            {!impact.cochange.length ? <li className="text-caption text-fg-secondary">{t("none")}</li> : null}
          </ul>
        </div>
      </div>
      <div className="mt-2 flex flex-wrap gap-1.5">
        {impact.modules.map((m) => (
          <Badge key={m}>{m.replace(/^module:/, "")}</Badge>
        ))}
      </div>
      {impact.tests.length ? <p className="mt-2 text-caption text-fg-secondary">{t("tests", { files: impact.tests.map((p) => p.split("/").slice(-1)[0]).join(", ") })}</p> : null}
      {impact.endpoints.length ? <p className="mt-1 text-caption text-fg-secondary">{t("endpoints", { list: impact.endpoints.map((e) => e.replace(/^endpoint:/, "")).join(", ") })}</p> : null}
    </section>
  );
}
