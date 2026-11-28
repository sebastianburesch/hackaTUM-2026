import * as Dialog from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router";

import { useOptionalAnalysisCtx } from "../../app/analysis-context";
import type { PaletteCommand } from "../../app/contracts";
import { apiGet, type Schemas } from "../../lib/api";
import { useDrawerState } from "../../lib/url-state";

type SearchOut = Schemas["SearchOut"];

/** Minimal command palette (backbone version): server search over the analysis plus registered commands. */
export default function CommandPalette({ open, onClose, commands }: { open: boolean; onClose: () => void; commands: PaletteCommand[] }) {
  const { t } = useTranslation("search");
  const [query, setQuery] = useState("");
  const ctx = useOptionalAnalysisCtx();
  const navigate = useNavigate();
  const drawer = useDrawerState();
  const { data } = useQuery({
    queryKey: ["search", ctx?.analysisId, query],
    queryFn: () => apiGet<SearchOut>(`/analyses/${ctx?.analysisId}/search`, { q: query }),
    enabled: Boolean(ctx && query.trim().length >= 2),
  });
  const visible = commands.filter((c) => !c.when || c.when(ctx)).filter((c) => !query || t(c.labelKey).toLowerCase().includes(query.toLowerCase()));
  const close = () => {
    setQuery("");
    onClose();
  };
  return (
    <Dialog.Root open={open} onOpenChange={(next) => (next ? undefined : close())}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-brand-900/30" />
        <Dialog.Content aria-describedby={undefined} className="fixed top-24 left-1/2 z-50 w-[min(640px,92vw)] -translate-x-1/2 rounded-lg border border-border bg-surface shadow-lg">
          <Dialog.Title className="sr-only">{t("title")}</Dialog.Title>
          <label className="flex items-center gap-3 border-b border-border px-4">
            <Search aria-hidden className="size-4 text-fg-secondary" />
            <input autoFocus value={query} onChange={(e) => setQuery(e.target.value)} placeholder={t("placeholder")} className="h-12 w-full bg-transparent text-body text-fg outline-none placeholder:text-fg-secondary" />
          </label>
          <ul className="max-h-96 overflow-y-auto p-2">
            {visible.map((command) => (
              <li key={command.id}>
                <button type="button" className="w-full rounded-md px-3 py-2 text-left text-small text-fg hover:bg-surface-subtle" onClick={() => { command.run({ navigate, analysis: ctx }); close(); }}>
                  {t(command.labelKey)}
                </button>
              </li>
            ))}
            {data?.hits.map((hit) => (
              <li key={`${hit.kind}:${hit.id}`}>
                <button
                  type="button"
                  className="flex w-full items-center justify-between gap-3 rounded-md px-3 py-2 text-left text-small text-fg hover:bg-surface-subtle"
                  onClick={() => {
                    if (hit.kind === "finding") drawer.openFinding(hit.id);
                    else drawer.openEntity(hit.id);
                    close();
                  }}
                >
                  <span className="truncate">{hit.label}</span>
                  <span className="text-caption text-fg-secondary">{hit.kind}</span>
                </button>
              </li>
            ))}
          </ul>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
