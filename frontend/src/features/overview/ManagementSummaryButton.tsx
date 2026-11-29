/**
 * "Management summary" download next to the export menu: a one-page PDF or a three-slide PowerPoint with the key
 * figures (score, areas, findings, trend, top 5 fixes). Generated in the browser from the data the dashboard
 * already shows; the renderers are loaded only when a download is requested.
 */
import * as Popover from "@radix-ui/react-popover";
import { useQueryClient } from "@tanstack/react-query";
import { Briefcase, FileText, Loader2, Presentation } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useAnalysisCtx } from "../../app/analysis-context";
import { apiGet, getView, type FindingPage, type Schemas } from "../../lib/api";
import { useOverview } from "../../lib/queries";
import { Button } from "../../ui";
import { buildSummary } from "./management-summary/model";

type Format = "pdf" | "pptx";

export function ManagementSummaryButton() {
  const ctx = useAnalysisCtx();
  const { t } = useTranslation();
  const overview = useOverview(ctx.analysisId);
  const client = useQueryClient();
  const [busy, setBusy] = useState<Format | null>(null);
  const [error, setError] = useState(false);
  const [open, setOpen] = useState(false);

  const download = async (format: Format) => {
    if (!overview.data) return;
    setBusy(format);
    setError(false);
    try {
      const [page, index] = await Promise.all([
        client.fetchQuery({ queryKey: ["management-summary", "findings", ctx.analysisId], queryFn: () => apiGet<FindingPage>(`/analyses/${ctx.analysisId}/findings`, { limit: 100 }), staleTime: Number.POSITIVE_INFINITY }),
        getView<Schemas["FindingsIndexView"]>(ctx.analysisId, "view.findings_index").catch(() => null),
      ]);
      const repo = ctx.project?.repos.find((r) => r.key === ctx.analysis.repoKey) ?? (ctx.project?.repos.length === 1 ? ctx.project.repos[0] : undefined);
      const summary = buildSummary({
        overview: overview.data,
        findings: page.items,
        ranks: page.ranks,
        total: page.total,
        severityCounts: index ? Object.fromEntries(index.severities.map((f) => [f.value, f.count])) : null,
        project: ctx.project?.name ?? "Analysis",
        repository: repo?.url.replace(/^https?:\/\//, "") ?? (ctx.kind === "system" ? `System of ${ctx.repoKeys.length} repositories` : null),
        areaName: (d) => t(`dimension.${d}`),
      });
      if (format === "pdf") (await import("./management-summary/pdf")).renderPdf(summary);
      else await (await import("./management-summary/pptx")).renderPptx(summary);
      setOpen(false);
    } catch {
      setError(true);
    } finally {
      setBusy(null);
    }
  };

  const item = (format: Format, Icon: typeof FileText, title: string, hint: string) => (
    <button
      type="button"
      onClick={() => void download(format)}
      disabled={busy !== null}
      className="flex w-full items-start gap-3 rounded-md px-3 py-2 text-left hover:bg-surface-subtle disabled:opacity-60"
    >
      {busy === format ? <Loader2 aria-hidden className="mt-0.5 size-4 animate-spin text-fg-secondary" /> : <Icon aria-hidden className="mt-0.5 size-4 text-fg-secondary" />}
      <span>
        <span className="block text-small font-semibold text-fg">{title}</span>
        <span className="block text-caption text-fg-secondary">{hint}</span>
      </span>
    </button>
  );

  return (
    <Popover.Root open={open} onOpenChange={setOpen}>
      <Popover.Trigger asChild>
        <Button variant="secondary" disabled={!overview.data} title="Short summary with the key figures for management">
          <Briefcase aria-hidden />
          Management summary
        </Button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content align="end" sideOffset={6} className="z-50 w-72 rounded-lg border border-border bg-surface p-1.5 text-small text-fg shadow-md">
          {item("pdf", FileText, "PDF · one page", "Score, areas, findings, trend and the top 5 fixes")}
          {item("pptx", Presentation, "PowerPoint · 3 slides", "Same content with editable charts")}
          {error ? <p className="px-3 py-1.5 text-caption text-danger-text">The summary could not be created.</p> : null}
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}
