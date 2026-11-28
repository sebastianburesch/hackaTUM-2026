/** Export of the analysis (PowerPoint, PDF/HTML/Markdown report, SARIF) via the export jobs. */
import { useMutation, useQuery } from "@tanstack/react-query";
import { Download, Loader2 } from "lucide-react";
import { useState } from "react";

import { API_BASE, apiGet, apiSend, type Schemas } from "../../lib/api";
import { Button, ui } from "../../ui";

type ExportOut = Schemas["ExportOut"];
const TYPES = [
  { value: "pptx", label: "PowerPoint deck" },
  { value: "report_pdf", label: "Report (PDF)" },
  { value: "report_html", label: "Report (HTML)" },
  { value: "report_md", label: "Report (Markdown)" },
  { value: "sarif", label: "Findings (SARIF)" },
];

export function ExportMenu({ analysisId }: { analysisId: string }) {
  const [type, setType] = useState("pptx");
  const [exportId, setExportId] = useState<string | null>(null);
  const start = useMutation({
    mutationFn: () => apiSend<ExportOut>("POST", `/analyses/${analysisId}/exports`, { type }),
    onSuccess: (out) => setExportId(out.id),
  });
  const status = useQuery({
    queryKey: ["export", exportId],
    queryFn: () => apiGet<ExportOut>(`/exports/${exportId}`),
    enabled: Boolean(exportId),
    refetchInterval: (q) => (q.state.data && ["succeeded", "failed"].includes(q.state.data.status) ? false : 1500),
  });
  const running = start.isPending || (exportId !== null && !["succeeded", "failed"].includes(status.data?.status ?? ""));
  return (
    <div className="flex flex-wrap items-center gap-2">
      <ui.Select label="Export format" value={type} onValueChange={(v) => { setType(v); setExportId(null); }} options={TYPES} />
      {status.data?.status === "succeeded" ? (
        <Button variant="primary" asChild>
          <a href={status.data.downloadUrl ?? `${API_BASE}/exports/${status.data.id}/download`}>
            <Download aria-hidden />
            Download
          </a>
        </Button>
      ) : (
        <Button variant="secondary" onClick={() => start.mutate()} disabled={running}>
          {running ? <Loader2 aria-hidden className="animate-spin" /> : <Download aria-hidden />}
          {running ? "Exporting …" : "Export"}
        </Button>
      )}
      {status.data?.status === "failed" || start.error ? <span className="text-caption text-danger-text">Export failed</span> : null}
    </div>
  );
}
