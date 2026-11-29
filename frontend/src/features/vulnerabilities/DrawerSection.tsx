/** Finding-drawer section for SEC-* findings (FE-06): advisory details, manifest line, import sites. */
import { useTranslation } from "react-i18next";

import type { FindingOut } from "../../lib/api";
import { formatNumber, formatPercent } from "../../lib/format";
import { useView } from "../../lib/queries";
import { Badge } from "../../ui";
import { ReachabilityBadge, vulnerabilityFor, type SecurityView } from "./shared";

export default function SecurityDrawerSection({ finding, analysisId }: { finding: FindingOut; analysisId: string }) {
  const { t } = useTranslation("vulnerabilities");
  const view = useView<SecurityView>(analysisId, "view.security", { retry: false });
  const vuln = view.data ? vulnerabilityFor(finding, view.data.vulnerabilities) : undefined;
  if (!vuln) return null;
  return (
    <section aria-label={t("section.title")}>
      <h3 className="mb-2 text-overline uppercase text-fg-secondary">{t("section.title")}</h3>
      <div className="space-y-2 rounded-md border border-border p-3 text-small">
        <div className="flex flex-wrap items-center gap-2">
          <code className="font-mono text-fg">{vuln.osvId}</code>
          {vuln.aliases.map((a) => (
            <Badge key={a}>{a}</Badge>
          ))}
          <ReachabilityBadge vuln={vuln} />
          {vuln.kev ? <Badge tone="danger">{t("vulns.kev")}</Badge> : null}
        </div>
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1">
          <dt className="text-fg-secondary">{t("vulns.package")}</dt>
          <dd className="font-mono">
            {vuln.package}
            {vuln.version ? `@${vuln.version}` : ""} ({vuln.ecosystem})
          </dd>
          <dt className="text-fg-secondary">EPSS / CVSS</dt>
          <dd>
            {formatPercent(vuln.epss, 1)} / {formatNumber(vuln.cvss, 1)}
          </dd>
          <dt className="text-fg-secondary">{t("vulns.fix")}</dt>
          <dd>{vuln.fixedVersions.length ? vuln.fixedVersions.join(", ") : t("vulns.noFix")}</dd>
          <dt className="text-fg-secondary">{t("vulns.manifest")}</dt>
          <dd className="font-mono text-caption">{vuln.manifest ? `${vuln.manifest.path}:${vuln.manifest.startLine}` : "–"}</dd>
        </dl>
        <div>
          <p className="text-fg-secondary">{t("section.importers", { count: vuln.importers.length })}</p>
          <ul className="mt-1 space-y-0.5 font-mono text-caption">
            {vuln.importers.slice(0, 10).map((s) => (
              <li key={`${s.path}:${s.startLine}`}>
                {s.path}:{s.startLine}
              </li>
            ))}
          </ul>
        </div>
      </div>
    </section>
  );
}
