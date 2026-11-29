/** One line in the finding drawer for erosion findings: boundary bug fixes since the birth, link to the detail. */
import { useTranslation } from "react-i18next";
import { Link } from "react-router";

import { useOptionalAnalysisCtx } from "../../app/analysis-context";
import type { FindingOut } from "../../lib/api";
import { formatDate } from "../../lib/format";
import { birthOf, useErosionObject } from "./api";

export default function ErosionDrawerSection({ finding, analysisId }: { finding: FindingOut; analysisId: string }) {
  const { t } = useTranslation("erosion");
  const ctx = useOptionalAnalysisCtx();
  const { data } = useErosionObject(analysisId, finding.fingerprint);
  if (!data || ctx?.kind === "system") return null;
  const birth = birthOf(data);
  const href = ctx ? `/projects/${ctx.projectId}/a/${analysisId}/erosion?object=${finding.fingerprint}` : null;
  const text =
    data.cost && birth?.commit
      ? t("drawer.line", { count: data.cost.boundaryFixesAfter, date: formatDate(birth.commit.date) })
      : t("drawer.since", { date: data.claimParams?.date ? formatDate(String(data.claimParams.date)) : "–" });
  return (
    <section aria-label={t("drawer.title")}>
      <h3 className="mb-2 text-overline uppercase text-fg-secondary">{t("drawer.title")}</h3>
      <p className="text-small text-fg">
        {text}
        {href ? (
          <>
            {" · "}
            <Link to={href} className="text-link hover:underline">
              {t("drawer.open")}
            </Link>
          </>
        ) : null}
      </p>
    </section>
  );
}
