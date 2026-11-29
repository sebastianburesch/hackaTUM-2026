/** Settings (FE-11): per project the local code folders for the IDE links; globally the AI cost overview. */
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Check, FolderOpen } from "lucide-react";
import { useState } from "react";

import { useOptionalAnalysisCtx } from "../../app/analysis-context";
import { apiGet, type Schemas } from "../../lib/api";
import { formatDateTime, formatNumber } from "../../lib/format";
import { projectPaths, readIdeSettings, writeProjectPaths } from "../../lib/ide";
import { Badge, Button, Card, CardHeader, ErrorState, LoadingState, PageHeader, ui } from "../../ui";
import { isAbsolute, joinPath, parentOf, pickerSupported, pickFolder, readBase, repoSlug, writeBase } from "./folder-picker";

type Usage = Schemas["LlmUsageOut"];
const eur = (v: number) => `${formatNumber(v, 4)} €`;

export default function SettingsPage() {
  const ctx = useOptionalAnalysisCtx();
  return (
    <div className="space-y-4">
      <PageHeader
        title={ctx ? "Project settings" : "Settings"}
        subtitle={ctx ? `${ctx.project?.name ?? "Project"} · the code folders are stored in this browser` : "The code folders for the IDE links are set per project in the project settings."}
      />
      {ctx ? <IdeSettingsCard projectId={ctx.projectId} /> : null}
      <AiCostCard />
    </div>
  );
}

type PickNote = { tone: "ok" | "warn"; text: string };

function IdeSettingsCard({ projectId }: { projectId: string }) {
  const ctx = useOptionalAnalysisCtx();
  const keys = ctx?.repoKeys.length ? ctx.repoKeys : [""];
  const [paths, setPaths] = useState<Record<string, string>>(() => projectPaths(readIdeSettings(), projectId, keys));
  const [base, setBase] = useState(readBase);
  const [notes, setNotes] = useState<Record<string, PickNote | undefined>>({});
  const [saved, setSaved] = useState(false);
  const extra = Object.keys(paths).filter((k) => !keys.includes(k));
  const needsBase = Object.values(paths).some((p) => p.trim() && !isAbsolute(p));

  const repoUrl = (key: string) => (ctx?.project?.repos ?? []).find((r) => r.key === key)?.url ?? (ctx?.project?.repos.length === 1 ? ctx.project.repos[0]?.url : undefined);
  const knownBase = () => base.trim() || Object.values(paths).map(parentOf).find((p): p is string => Boolean(p)) || "";

  const browse = async (key: string) => {
    const picked = await pickFolder();
    if (!picked) return;
    setSaved(false);
    const root = knownBase();
    if (root && !base.trim()) setBase(root);
    setPaths((p) => ({ ...p, [key]: joinPath(root, picked.name) }));
    const expected = repoSlug(repoUrl(key));
    const actual = repoSlug(picked.remote);
    const note: PickNote = !picked.isGit
      ? { tone: "warn", text: pickerSupported() ? "No .git folder found – is this the repository's root folder?" : "Folder selected (this browser cannot check the Git remote)." }
      : expected && actual && expected !== actual
        ? { tone: "warn", text: `Git remote is ${actual}, but this analysis is ${expected}.` }
        : { tone: "ok", text: actual ? `Git repository ${actual}` : "Git repository" };
    setNotes((n) => ({ ...n, [key]: note }));
  };

  const applyBase = (value: string) => {
    setSaved(false);
    setBase(value);
    // Folder names picked before the parent folder was known become absolute paths.
    setPaths((p) => Object.fromEntries(Object.entries(p).map(([k, v]) => [k, v.trim() && !isAbsolute(v) && value.trim() ? joinPath(value, v.trim()) : v])));
  };

  return (
    <Card>
      <CardHeader
        title="Local code folders"
        subtitle="Choose the folder that holds the code of each repository of this project – findings and code views then open the file directly in VS Code, Cursor or IntelliJ."
      />
      <form
        className="space-y-3"
        onSubmit={(e) => {
          e.preventDefault();
          writeProjectPaths(projectId, paths);
          writeBase(base);
          setSaved(true);
        }}
      >
        {[...keys, ...extra].map((key) => (
          <div key={key || "default"} className="grid gap-1 sm:grid-cols-[12rem_1fr] sm:items-start">
            <label htmlFor={`clone-${key || "default"}`} className="text-small font-semibold text-fg sm:pt-2">
              {key || "Repository"}
            </label>
            <div className="space-y-1">
              <div className="flex gap-2">
                <ui.Input
                  id={`clone-${key || "default"}`}
                  value={paths[key] ?? ""}
                  placeholder="e.g. C:\code\my-repo or /home/me/my-repo"
                  onChange={(e) => {
                    setSaved(false);
                    setNotes((n) => ({ ...n, [key]: undefined }));
                    setPaths((p) => ({ ...p, [key]: e.target.value }));
                  }}
                />
                <Button type="button" variant="secondary" onClick={() => void browse(key)} title="Choose the local clone folder">
                  <FolderOpen aria-hidden />
                  Browse …
                </Button>
              </div>
              {notes[key] ? (
                <p className={notes[key].tone === "ok" ? "inline-flex items-center gap-1 text-caption text-success-text" : "inline-flex items-center gap-1 text-caption text-warning-text"}>
                  {notes[key].tone === "ok" ? <Check aria-hidden className="size-3.5" /> : <AlertTriangle aria-hidden className="size-3.5" />}
                  {notes[key].text}
                </p>
              ) : null}
            </div>
          </div>
        ))}
        {needsBase || base ? (
          <div className="grid gap-1 sm:grid-cols-[12rem_1fr] sm:items-start">
            <label htmlFor="clone-base" className="text-small font-semibold text-fg sm:pt-2">
              Parent folder
            </label>
            <div className="space-y-1">
              <ui.Input id="clone-base" value={base} placeholder="e.g. C:\Users\me\code" onChange={(e) => applyBase(e.target.value)} />
              <p className="text-caption text-fg-secondary">
                Browsers only reveal the name of a chosen folder, not where it lives. Enter the folder that contains your clones once – it is remembered for every repository.
              </p>
            </div>
          </div>
        ) : null}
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
