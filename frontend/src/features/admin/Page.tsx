import { useQuery } from "@tanstack/react-query";
import { useTranslation } from "react-i18next";

import { apiGet, type Schemas } from "../../lib/api";
import { formatDateTime, formatNumber, formatPercent } from "../../lib/format";
import { Card, CardHeader, ErrorState, LoadingState, PageHeader } from "../../ui";

type Usage = Schemas["LlmUsageOut"];
type Recent = Usage["recent"][number];

/** `/admin/llm` (FE-11): AI usage across all analyses – tokens, cost, cache, today's spend vs. daily budget. */
export default function AdminLlmPage() {
  const { t } = useTranslation("admin");
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ["admin-llm"], queryFn: () => apiGet<Usage>("/admin/llm-usage") });
  if (isLoading) return <LoadingState rows={3} />;
  if (error || !data) return <ErrorState error={error} onRetry={() => void refetch()} />;
  const recent = (data.recent ?? []) as Recent[];
  const budgetShare = data.dailyBudgetEur ? data.costTodayEur / data.dailyBudgetEur : null;
  return (
    <div className="space-y-4">
      <PageHeader title={t("title")} subtitle={t("subtitle")} />
      <dl className="grid grid-cols-2 gap-3 md:grid-cols-5">
        {[
          [t("calls"), formatNumber(data.calls)],
          [t("tokens"), formatNumber((data.inputTokens ?? 0) + (data.outputTokens ?? 0))],
          [t("cost"), `${formatNumber(data.costEur, 2)} €`],
          [t("cache"), formatPercent(data.calls ? data.cachedCalls / data.calls : null)],
          [t("today"), `${formatNumber(data.costTodayEur, 2)} / ${formatNumber(data.dailyBudgetEur, 2)} €`],
        ].map(([label, value]) => (
          <Card key={label} className="p-3">
            <dt className="text-caption text-fg-secondary">{label}</dt>
            <dd className="text-kpi tabular-nums text-fg">{value}</dd>
          </Card>
        ))}
      </dl>
      {budgetShare !== null ? (
        <div className="h-2 w-full rounded-full bg-track" role="meter" aria-valuemin={0} aria-valuemax={1} aria-valuenow={budgetShare} aria-label={t("budget")}>
          <div className={`h-2 rounded-full ${budgetShare > 0.9 ? "bg-danger-text" : "bg-success-text"}`} style={{ width: `${Math.min(100, budgetShare * 100)}%` }} />
        </div>
      ) : null}
      <Card>
        <CardHeader title={t("recent")} />
        {recent.length ? (
          <table className="w-full text-small">
            <thead>
              <tr className="text-left text-caption text-fg-secondary">
                {Object.keys(recent[0] ?? {}).map((k) => (
                  <th key={k} className="font-normal">
                    {t(`col.${k}`, { defaultValue: k })}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {recent.map((row, i) => (
                <tr key={i} className="border-t border-border">
                  {Object.entries(row).map(([k, v]) => (
                    <td key={k} className="py-1 tabular-nums">
                      {typeof v === "number" ? formatNumber(v, Number.isInteger(v) ? 0 : 4) : typeof v === "string" && /^\d{4}-\d{2}-\d{2}T/.test(v) ? formatDateTime(v) : String(v ?? "–")}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        ) : (
          <p className="text-small text-fg-secondary">{t("none")}</p>
        )}
      </Card>
    </div>
  );
}
