/** Settings (FE-11): local clone paths for the IDE links and the AI cost overview. */
import { useQuery } from "@tanstack/react-query";
import { Check } from "lucide-react";
import { useState } from "react";

import { useOptionalAnalysisCtx } from "../../app/analysis-context";
import { apiGet, type Schemas } from "../../lib/api";
import { formatDateTime, formatNumber } from "../../lib/format";
import { readIdeSettings, writeIdeSettings } from "../../lib/ide";
import { Badge, Button, Card, CardHeader, ErrorState, LoadingState, PageHeader, ui } from "../../ui";

type Usage = Schemas["LlmUsageOut"];
const eur = (v: number) => `${formatNumber(v, 4)} €`;

export default function SettingsPage() {
  return (
    <div className="space-y-4">
      <PageHeader title="Settings" subtitle="Stored in this browser; the AI cost is tracked by the server." />
      <IdeSettingsCard />
      <AiCostCard />
    </div>
  );
}

function IdeSettingsCard() {
  const ctx = useOptionalAnalysisCtx();
  const keys = ctx?.repoKeys.length ? ctx.repoKeys : [""];
  const [paths, setPaths] = useState<Record<string, string>>(() => readIdeSettings().paths);
  const [saved, setSaved] = useState(false);
  const extra = Object.keys(paths).filter((k) => !keys.includes(k));
  return (
    <Card>
      <CardHeader title="IDE links" subtitle="Local clone path per repository – code views then offer “Open in VS Code / Cursor / IntelliJ”." />
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          writeIdeSettings({ paths: Object.fromEntries(Object.entries(paths).filter(([, v]) => v.trim())) });
          setSaved(true);
        }}
      >
        {[...keys, ...extra].map((key) => (
          <label key={key || "default"} className="grid gap-1 sm:grid-cols-[12rem_1fr] sm:items-center">
            <span className="text-small font-semibold text-fg">{key || "Repository"}</span>
            <ui.Input
              value={paths[key] ?? ""}
              placeholder="e.g. C:\code\my-repo or /home/me/my-repo"
              onChange={(e) => {
                setSaved(false);
                setPaths((p) => ({ ...p, [key]: e.target.value }));
              }}
            />
          </label>
        ))}
        <div className="flex items-center gap-3">
          <Button type="submit" variant="primary">
            Save
          </Button>
          {saved ? (
            <span className="inline-flex items-center gap-1 text-small text-success-text">
              <Check aria-hidden className="size-4" />
              Saved
            </span>
          ) : null}
        </div>
      </form>
    </Card>
  );
}

function AiCostCard() {
  const { data, isLoading, error, refetch } = useQuery({ queryKey: ["llm-usage"], queryFn: () => apiGet<Usage>("/admin/llm-usage"), retry: false });
  return (
    <Card>
      <CardHeader title="AI cost" subtitle="Language-model calls of this server (summaries, actions, explanations). Cached answers cost nothing." />
      {isLoading ? <LoadingState rows={2} /> : null}
      {error ? <ErrorState error={error} onRetry={() => void refetch()} /> : null}
      {data ? (
        <div className="space-y-4">
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <Kpi label="Cost (last 500 calls)" value={eur(data.costEur)} />
            <Kpi label="Cost last 24 h" value={eur(data.costTodayEur)} />
            <Kpi label="Daily budget" value={data.dailyBudgetEur === null || data.dailyBudgetEur === undefined ? "–" : eur(data.dailyBudgetEur)} />
            <Kpi label="Calls (cached)" value={`${formatNumber(data.calls)} (${formatNumber(data.cachedCalls)})`} />
          </div>
          {data.dailyBudgetEur ? <ui.Progress value={Math.min(100, (data.costTodayEur / data.dailyBudgetEur) * 100)} label="Budget used today" /> : null}
          <p className="text-caption text-fg-secondary">
            Tokens: {formatNumber(data.inputTokens)} in · {formatNumber(data.outputTokens)} out
          </p>
          {data.recent.length ? (
            <ui.Table>
              <ui.TableHeader>
                <ui.TableRow>
                  <ui.TableHead>Time</ui.TableHead>
                  <ui.TableHead>Purpose</ui.TableHead>
                  <ui.TableHead>Model</ui.TableHead>
                  <ui.TableHead className="text-right">Tokens</ui.TableHead>
                  <ui.TableHead className="text-right">Cost</ui.TableHead>
                </ui.TableRow>
              </ui.TableHeader>
              <ui.TableBody>
                {data.recent.map((c) => (
                  <ui.TableRow key={String(c.id)}>
                    <ui.TableCell>{formatDateTime(String(c.createdAt))}</ui.TableCell>
                    <ui.TableCell>
                      {String(c.purpose).replace(/_/g, " ")} {c.cached ? <Badge tone="neutral">cached</Badge> : null}
                    </ui.TableCell>
                    <ui.TableCell className="font-mono text-caption">{String(c.model)}</ui.TableCell>
                    <ui.TableCell className="text-right tabular-nums">{formatNumber(Number(c.inputTokens) + Number(c.outputTokens))}</ui.TableCell>
                    <ui.TableCell className="text-right tabular-nums">{eur(Number(c.costEur))}</ui.TableCell>
                  </ui.TableRow>
                ))}
              </ui.TableBody>
            </ui.Table>
          ) : (
            <p className="text-small text-fg-secondary">No AI calls yet.</p>
          )}
        </div>
      ) : null}
    </Card>
  );
}

function Kpi({ label, value }: { label: string; value: string }) {
  return (
    <div className="rounded-md border border-border p-3">
      <p className="text-overline uppercase text-fg-secondary">{label}</p>
      <p className="mt-1 text-h3 tabular-nums text-fg">{value}</p>
    </div>
  );
}
