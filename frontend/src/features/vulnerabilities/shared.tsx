/** FE-06 shared bits: reachability badge, vulnerability lookup for findings. */
import { Crosshair, FileCode, Package } from "lucide-react";
import { useTranslation } from "react-i18next";

import type { FindingOut, Schemas } from "../../lib/api";
import { formatPercent } from "../../lib/format";
import { Badge } from "../../ui";

export type SecurityView = Schemas["SecurityView"];
export type Vulnerability = Schemas["Vulnerability"];

const REACH_ICON = { declared: Package, imported: FileCode, symbol_reached: Crosshair } as const;
const REACH_TONE = { declared: "neutral", imported: "warning", symbol_reached: "danger" } as const;

export function ReachabilityBadge({ vuln }: { vuln: Vulnerability }) {
  const { t } = useTranslation("vulnerabilities");
  const Icon = REACH_ICON[vuln.reachability];
  return (
    <Badge tone={REACH_TONE[vuln.reachability]} title={t("reach.confidence", { value: formatPercent(vuln.reachabilityConfidence) })}>
      <Icon aria-hidden />
      {t(`reach.${vuln.reachability}`)}
    </Badge>
  );
}

/** The vulnerability a SEC finding refers to: by advisory ID in tags/facts, else by manifest location. */
export function vulnerabilityFor(finding: FindingOut, vulns: Vulnerability[]): Vulnerability | undefined {
  const text = [...finding.tags, finding.title, ...finding.facts.map((f) => f.label)].join(" ");
  return (
    vulns.find((v) => [v.osvId, ...v.aliases].some((id) => text.includes(id))) ??
    vulns.find((v) => v.manifest && finding.primarySpan && v.manifest.path === finding.primarySpan.path && v.manifest.startLine === finding.primarySpan.startLine)
  );
}
