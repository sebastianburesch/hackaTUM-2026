import * as Dialog from "@radix-ui/react-dialog";
import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, Boxes, CornerDownLeft, File, Gauge, Globe, LayoutDashboard, Search, Sparkles, SquareFunction, type LucideIcon } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router";

import { useOptionalAnalysisCtx } from "../../app/analysis-context";
import type { PaletteCommand } from "../../app/contracts";
import { navHref, registry } from "../../app/features";
import { apiGet, type Schemas } from "../../lib/api";
import { cn } from "../../lib/cn";
import { useDrawerState } from "../../lib/url-state";

type SearchOut = Schemas["SearchOut"];
type Hit = Schemas["SearchHit"];

const KIND_ICON: Record<Hit["kind"], LucideIcon> = { module: Boxes, file: File, symbol: SquareFunction, endpoint: Globe, finding: AlertTriangle, metric: Gauge, view: LayoutDashboard };
const KIND_ORDER: Hit["kind"][] = ["finding", "module", "file", "symbol", "endpoint", "metric", "view"];

export interface PaletteItem {
  id: string;
  section: string;
  label: string;
  hint?: string;
  icon: LucideIcon;
  run: () => void;
}

/** Simple fuzzy match: all query characters in order (case-insensitive); lower score = better. */
export function fuzzyScore(text: string, query: string): number | null {
  const t = text.toLowerCase();
  const q = query.trim().toLowerCase();
  if (!q) return 0;
  const direct = t.indexOf(q);
  if (direct >= 0) return direct;
  let pos = -1;
  let gaps = 0;
  for (const ch of q) {
    const next = t.indexOf(ch, pos + 1);
    if (next < 0) return null;
    gaps += next - pos - 1;
    pos = next;
  }
  return 100 + gaps;
}

/**
 * Command palette (FE-13, `⌘K`/`Ctrl+K`): views, commands of all features and server search over modules, files,
 * symbols, endpoints, findings and metrics. Keyboard: ↑/↓, Enter, Esc. (`cmdk` would need a new dependency; this is
 * the same interaction pattern with the ARIA combobox/listbox roles.)
 */
export default function CommandPalette({ open, onClose, commands }: { open: boolean; onClose: () => void; commands: PaletteCommand[] }) {
  const { t } = useTranslation("search");
  const [query, setQuery] = useState("");
  const [debounced, setDebounced] = useState("");
  const [active, setActive] = useState(0);
  const listRef = useRef<HTMLUListElement>(null);
  const ctx = useOptionalAnalysisCtx();
  const navigate = useNavigate();
  const drawer = useDrawerState();

  useEffect(() => {
    const handle = window.setTimeout(() => setDebounced(query.trim()), 150);
    return () => window.clearTimeout(handle);
  }, [query]);

  const { data, isFetching } = useQuery({
    queryKey: ["search", ctx?.analysisId, debounced],
    queryFn: () => apiGet<SearchOut>(`/analyses/${ctx?.analysisId}/search`, { q: debounced }),
    enabled: Boolean(ctx && debounced.length >= 2),
    staleTime: 60_000,
  });

  const close = () => {
    setQuery("");
    onClose();
  };

  const items = useMemo<PaletteItem[]>(() => {
    const params = { pid: ctx?.projectId, aid: ctx?.analysisId };
    const views: PaletteItem[] = registry.nav
      .filter((n) => !n.when || (ctx && n.when(ctx)))
      .flatMap((n) => {
        const href = navHref(n, params);
        return href ? [{ id: `view:${n.key}`, section: "views", label: t(n.labelKey), icon: n.icon, run: () => void navigate(href) }] : [];
      });
    const actions: PaletteItem[] = commands
      .filter((c) => !c.when || c.when(ctx))
      .map((c) => ({ id: `cmd:${c.id}`, section: c.section, label: t(c.labelKey), hint: c.shortcut, icon: Sparkles, run: () => c.run({ navigate: (to) => void navigate(to), analysis: ctx }) }));
    const local = [...views, ...actions]
      .map((item) => ({ item, score: fuzzyScore(item.label, query) }))
      .filter((x): x is { item: PaletteItem; score: number } => x.score !== null)
      .sort((a, b) => a.score - b.score || a.item.label.localeCompare(b.item.label))
      .map((x) => x.item);
    const hits: PaletteItem[] = [...(data?.hits ?? [])]
      .sort((a, b) => KIND_ORDER.indexOf(a.kind) - KIND_ORDER.indexOf(b.kind) || b.score - a.score)
      .map((hit) => ({
        id: `hit:${hit.kind}:${hit.id}`,
        section: hit.kind,
        label: hit.label,
        hint: hit.detail?.replace(/^[a-z]+:/, "") ?? undefined,
        icon: KIND_ICON[hit.kind],
        run: () => {
          if (hit.kind === "finding") drawer.openFinding(hit.id);
          else if (hit.kind === "view" && ctx) void navigate(`/projects/${ctx.projectId}/a/${ctx.analysisId}/${hit.id.replace(/^view\./, "").split(".")[0] ?? ""}`);
          else if (hit.kind === "metric" && ctx) void navigate(`/projects/${ctx.projectId}/a/${ctx.analysisId}/methodology#metric-${hit.id}`);
          else drawer.openEntity(hit.id);
        },
      }));
    return [...local, ...hits];
  }, [commands, ctx, data, drawer, navigate, query, t]);

  useEffect(() => setActive(0), [query, data]);
  useEffect(() => {
    listRef.current?.querySelector<HTMLElement>(`[data-index="${active}"]`)?.scrollIntoView?.({ block: "nearest" });
  }, [active]);

  const runItem = (item: PaletteItem | undefined) => {
    if (!item) return;
    item.run();
    close();
  };

  const onKeyDown = (e: KeyboardEvent<HTMLInputElement>) => {
    if (e.key === "ArrowDown") {
      e.preventDefault();
      setActive((i) => Math.min(items.length - 1, i + 1));
    } else if (e.key === "ArrowUp") {
      e.preventDefault();
      setActive((i) => Math.max(0, i - 1));
    } else if (e.key === "Enter") {
      e.preventDefault();
      runItem(items[active]);
    }
  };

  let lastSection = "";
  return (
    <Dialog.Root open={open} onOpenChange={(next) => (next ? undefined : close())}>
      <Dialog.Portal>
        <Dialog.Overlay className="fixed inset-0 z-40 bg-brand-900/30" />
        <Dialog.Content aria-describedby={undefined} className="fixed top-24 left-1/2 z-50 w-[min(680px,92vw)] -translate-x-1/2 rounded-lg border border-border bg-surface shadow-lg">
          <Dialog.Title className="sr-only">{t("title")}</Dialog.Title>
          <label className="flex items-center gap-3 border-b border-border px-4">
            <Search aria-hidden className="size-4 text-fg-secondary" />
            <input
              autoFocus
              role="combobox"
              aria-expanded
              aria-controls="palette-list"
              aria-activedescendant={items[active] ? `palette-${active}` : undefined}
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={onKeyDown}
              placeholder={ctx ? t("placeholder") : t("placeholderGlobal")}
              className="h-12 w-full bg-transparent text-body text-fg outline-none placeholder:text-fg-secondary"
            />
            {isFetching ? <span className="text-caption text-fg-secondary">{t("searching")}</span> : null}
          </label>
          <ul id="palette-list" ref={listRef} role="listbox" aria-label={t("title")} className="max-h-[420px] overflow-y-auto p-2">
            {items.map((item, index) => {
              const header = item.section !== lastSection ? t(`section.${item.section}`, { defaultValue: item.section }) : null;
              lastSection = item.section;
              const Icon = item.icon;
              return (
                <li key={item.id} role="presentation">
                  {header ? <p className="px-3 pt-2 pb-1 text-overline uppercase text-fg-secondary">{header}</p> : null}
                  <div
                    id={`palette-${index}`}
                    role="option"
                    aria-selected={index === active}
                    data-index={index}
                    tabIndex={-1}
                    onMouseMove={() => setActive(index)}
                    onClick={() => runItem(item)}
                    className={cn("flex cursor-pointer items-center gap-3 rounded-md px-3 py-2 text-small text-fg", index === active && "bg-surface-subtle")}
                  >
                    <Icon aria-hidden className="size-4 shrink-0 text-fg-secondary" />
                    <span className="truncate">{item.label}</span>
                    {item.hint ? <span className="ml-auto truncate font-mono text-caption text-fg-secondary">{item.hint}</span> : null}
                    {index === active ? <CornerDownLeft aria-hidden className="size-3.5 shrink-0 text-fg-secondary" /> : null}
                  </div>
                </li>
              );
            })}
            {!items.length ? <li className="px-3 py-6 text-center text-small text-fg-secondary">{debounced.length >= 2 ? t("noResults") : t("hint")}</li> : null}
          </ul>
          <p className="border-t border-border px-4 py-2 text-caption text-fg-secondary">{t("keys")}</p>
        </Dialog.Content>
      </Dialog.Portal>
    </Dialog.Root>
  );
}
