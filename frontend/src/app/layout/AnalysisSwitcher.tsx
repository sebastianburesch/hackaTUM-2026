/**
 * Repository switcher for projects with several repositories: "Whole system" is the system analysis, every
 * repository has its own complete analysis (the parts of the system run). Switching navigates to that analysis
 * and keeps the current page – pages that only exist for the other kind fall back to the overview.
 */
import { useLocation, useNavigate } from "react-router";
import { useTranslation } from "react-i18next";

import { useAnalysis } from "../../lib/queries";
import { ui } from "../../ui";
import type { AnalysisCtx } from "../contracts";

/** Pages that only exist for one kind of analysis (see the `when` of the feature navs). */
const SYSTEM_ONLY = new Set(["system"]);
const REPO_ONLY = new Set(["compare", "erosion"]);

export interface SwitchTarget {
  analysisId: string;
  kind: "repo" | "system";
}

/** Path of the same page in another analysis (`/projects/:pid/a/:aid/<page>/…`). */
export function switchPath(pathname: string, projectId: string, target: SwitchTarget): string {
  const rest = pathname.replace(/^\/projects\/[^/]+\/a\/[^/]+\/?/, "");
  const page = rest.split("/")[0] ?? "";
  const unavailable = target.kind === "repo" ? SYSTEM_ONLY.has(page) : REPO_ONLY.has(page);
  const base = `/projects/${projectId}/a/${target.analysisId}`;
  return unavailable || !page ? base : `${base}/${page}`;
}

export function AnalysisSwitcher({ ctx }: { ctx: AnalysisCtx }) {
  const { t } = useTranslation();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  // In a repo analysis: the newest system analysis of the project, if this repo analysis is one of its parts.
  const systemSummary = ctx.kind === "repo" ? ctx.project?.latestAnalyses.find((a) => a.kind === "system" && a.status === "succeeded") : undefined;
  const system = useAnalysis(systemSummary?.id);
  const systemAnalysis = ctx.kind === "system" ? ctx.analysis : system.data;
  const parts = (systemAnalysis?.systemParts ?? []).filter((p) => p.analysisId);
  if (!systemAnalysis || parts.length < 2) return null;
  if (ctx.kind === "repo" && !parts.some((p) => p.analysisId === ctx.analysisId)) return null;

  const value = ctx.kind === "system" ? "system" : ctx.analysisId;
  const options = [{ value: "system", label: t("repoFilter.all") }, ...parts.map((p) => ({ value: p.analysisId, label: p.repositoryKey }))];
  const select = (next: string) => {
    if (next === value) return;
    const target: SwitchTarget = next === "system" ? { analysisId: systemAnalysis.id, kind: "system" } : { analysisId: next, kind: "repo" };
    void navigate(switchPath(pathname, ctx.projectId, target));
  };
  return (
    <label className="inline-flex items-center gap-2 text-small text-fg-secondary">
      {t("repoFilter.label")}
      <ui.Select label={t("repoFilter.label")} value={value} onValueChange={select} options={options} />
    </label>
  );
}
