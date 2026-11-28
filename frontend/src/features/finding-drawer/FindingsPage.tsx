import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { useAnalysisCtx } from "../../app/analysis-context";
import type { FindingCardData, FindingOut } from "../../lib/api";
import { useFindings } from "../../lib/queries";
import { useDrawerState, useUrlState } from "../../lib/url-state";
import { EmptyState, ErrorState, FindingCard, LoadingState, PageHeader, Toggle } from "../../ui";
import { TopActions } from "./TopActions";

const DIMENSIONS = ["modularity", "analysability", "modifiability", "testability", "security", "knowledge"] as const;
const SEVERITIES = ["critical", "high", "medium", "low", "info"] as const;

function toCard(finding: FindingOut, rank: number | undefined): FindingCardData {
  return {
    fingerprint: finding.fingerprint,
    rank: rank ?? null,
    ruleId: finding.ruleId,
    title: finding.title,
    summary: finding.summary,
    dimension: finding.dimension,
    severity: finding.severity,
    isCandidate: finding.isCandidate,
    impact: finding.impact?.find((i) => i.dimension === "overall") ?? null,
    effort: finding.effort ?? null,
    primaryEntity: finding.entityIds[0] ?? null,
    primarySpan: finding.primarySpan ?? null,
    bundled: [],
    verdict: finding.judgement?.verdict ?? null,
  };
}

/** Full, filterable findings list (FE-12): filters in the URL, `j`/`k` to move, `Enter` to open (Abschnitt 28.12). */
export default function FindingsPage() {
  const { t } = useTranslation("finding-drawer");
  const ctx = useAnalysisCtx();
  const [filters, setFilters] = useUrlState(["dimension", "severity", "rule", "module", "repo", "q", "candidate"] as const);
  const params = Object.fromEntries(Object.entries(filters).filter(([, v]) => v)) as Record<string, string>;
  const { data, isLoading, error, refetch } = useFindings(ctx.analysisId, { ...params, limit: 200 });
  const drawer = useDrawerState();
  const [cursor, setCursor] = useState(0);
  const [q, setQ] = useState(filters.q ?? "");

  useEffect(() => {
    const handle = window.setTimeout(() => setFilters({ q: q.trim() || null }, { replace: true }), 250);
    return () => window.clearTimeout(handle);
  }, [q, setFilters]);

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      if (!data?.items.length || target?.closest("input, select, textarea, [role=dialog]")) return;
      if (e.key === "j") setCursor((c) => Math.min(data.items.length - 1, c + 1));
      if (e.key === "k") setCursor((c) => Math.max(0, c - 1));
      if (e.key === "Enter") {
        const item = data.items[cursor];
        if (item) drawer.openFinding(item.fingerprint);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [data, cursor, drawer]);

  const select = (key: "dimension" | "severity", value: string) => setFilters({ [key]: value || null }, { replace: true });

  return (
    <div className="space-y-4">
      <PageHeader title="Findings & Actions" subtitle={data ? t("total", { count: data.total }) : undefined} />
      <TopActions analysisId={ctx.analysisId} findings={data?.items ?? []} />
      <h2 className="pt-2 text-h3 text-fg">All findings</h2>
      <div className="flex flex-wrap items-center gap-3">
        <input
          value={q}
          onChange={(e) => setQ(e.target.value)}
          placeholder={t("filter.search")}
          aria-label={t("filter.search")}
          className="h-9 w-64 rounded-md border border-border bg-surface px-3 text-small text-fg"
        />
        <select aria-label={t("filter.dimension")} value={filters.dimension ?? ""} onChange={(e) => select("dimension", e.target.value)} className="h-9 rounded-md border border-border bg-surface px-2 text-small">
          <option value="">{t("filter.allDimensions")}</option>
          {DIMENSIONS.map((d) => (
            <option key={d} value={d}>
              {t(`common:dimension.${d}`)}
            </option>
          ))}
        </select>
        <select aria-label={t("filter.severity")} value={filters.severity ?? ""} onChange={(e) => select("severity", e.target.value)} className="h-9 rounded-md border border-border bg-surface px-2 text-small">
          <option value="">{t("filter.allSeverities")}</option>
          {SEVERITIES.map((s) => (
            <option key={s} value={s}>
              {t(`common:severity.${s}`)}
            </option>
          ))}
        </select>
        <Toggle pressed={filters.candidate === "false"} onChange={(v) => setFilters({ candidate: v ? "false" : null }, { replace: true })} label={t("filter.noCandidates")} />
        {Object.keys(params).length ? (
          <button
            type="button"
            className="text-small text-link hover:underline"
            onClick={() => {
              setQ("");
              setFilters({ dimension: null, severity: null, rule: null, module: null, q: null, candidate: null }, { replace: true });
            }}
          >
            {t("filter.reset")}
          </button>
        ) : null}
        {filters.rule || filters.module ? <span className="text-caption text-fg-secondary">{[filters.rule, filters.module].filter(Boolean).join(" · ")}</span> : null}
      </div>
      <p className="text-caption text-fg-secondary">{t("keyboard")}</p>
      {isLoading ? <LoadingState /> : null}
      {error ? <ErrorState error={error} onRetry={() => void refetch()} /> : null}
      {data && !data.items.length ? <EmptyState title={t("empty")} /> : null}
      <div className="space-y-2">
        {data?.items.map((finding, index) => (
          <div key={finding.fingerprint} className={index === cursor ? "rounded-md ring-2 ring-accent-400" : undefined}>
            <FindingCard variant="full" finding={toCard(finding, data.ranks[index])} onOpen={drawer.openFinding} active={drawer.finding === finding.fingerprint} />
          </div>
        ))}
      </div>
    </div>
  );
}
