/** DataTable – sortable, virtualized from 100 rows on (TanStack Virtual, Abschnitt 28.14). */
import { useVirtualizer } from "@tanstack/react-virtual";
import { ArrowDown, ArrowUp } from "lucide-react";
import { useMemo, useRef, useState, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { cn } from "../lib/cn";
import { EmptyState } from "./states";

export interface Column<T> {
  key: string;
  header: ReactNode;
  render: (row: T) => ReactNode;
  sortValue?: (row: T) => number | string;
  align?: "left" | "right";
  width?: string;
}

const VIRTUAL_FROM = 100;
const ROW_HEIGHT = 44;

export function DataTable<T>({ rows, columns, rowKey, caption, defaultSort, onRowClick, maxHeight = 560 }: {
  rows: T[];
  columns: Column<T>[];
  rowKey: (row: T) => string;
  caption: string;
  defaultSort?: { key: string; dir: "asc" | "desc" };
  onRowClick?: (row: T) => void;
  maxHeight?: number;
}) {
  const { t } = useTranslation();
  const [sort, setSort] = useState(defaultSort);
  const sorted = useMemo(() => {
    const column = columns.find((c) => c.key === sort?.key);
    if (!column?.sortValue || !sort) return rows;
    const value = column.sortValue;
    return [...rows].sort((a, b) => {
      const x = value(a);
      const y = value(b);
      const cmp = typeof x === "string" && typeof y === "string" ? x.localeCompare(y, "de") : Number(x) - Number(y);
      return sort.dir === "asc" ? cmp : -cmp;
    });
  }, [rows, columns, sort]);
  const parent = useRef<HTMLDivElement>(null);
  const virtual = sorted.length >= VIRTUAL_FROM;
  const virtualizer = useVirtualizer({ count: sorted.length, getScrollElement: () => parent.current, estimateSize: () => ROW_HEIGHT, overscan: 12, enabled: virtual });

  if (!rows.length) return <EmptyState />;
  const items = virtual ? virtualizer.getVirtualItems() : sorted.map((_, index) => ({ index, start: index * ROW_HEIGHT, key: index }));
  const grid = columns.map((c) => c.width ?? "minmax(0,1fr)").join(" ");

  return (
    <div role="table" aria-label={caption} aria-rowcount={sorted.length} className="overflow-hidden rounded-md border border-border">
      <div role="row" className="grid border-b border-border bg-surface-subtle text-caption text-fg-secondary" style={{ gridTemplateColumns: grid }}>
        {columns.map((column) => {
          const active = sort?.key === column.key;
          return (
            <div key={column.key} role="columnheader" aria-sort={active ? (sort?.dir === "asc" ? "ascending" : "descending") : "none"} className={cn("px-4 py-2.5", column.align === "right" && "text-right")}>
              {column.sortValue ? (
                <button
                  type="button"
                  className="inline-flex items-center gap-1 hover:text-fg"
                  aria-label={t("table.sort", { column: typeof column.header === "string" ? column.header : column.key })}
                  onClick={() => setSort({ key: column.key, dir: active && sort?.dir === "desc" ? "asc" : "desc" })}
                >
                  {column.header}
                  {active ? sort?.dir === "asc" ? <ArrowUp aria-hidden className="size-3" /> : <ArrowDown aria-hidden className="size-3" /> : null}
                </button>
              ) : (
                column.header
              )}
            </div>
          );
        })}
      </div>
      <div ref={parent} className="overflow-y-auto" style={{ maxHeight }}>
        <div style={{ height: virtual ? virtualizer.getTotalSize() : undefined, position: "relative" }}>
          {items.map((item) => {
            const row = sorted[item.index] as T;
            return (
              <div
                key={rowKey(row)}
                role="row"
                tabIndex={onRowClick ? 0 : undefined}
                onClick={onRowClick ? () => onRowClick(row) : undefined}
                onKeyDown={onRowClick ? (e) => (e.key === "Enter" ? onRowClick(row) : undefined) : undefined}
                className={cn("grid items-center border-b border-border text-small last:border-0", onRowClick && "cursor-pointer hover:bg-surface-subtle")}
                style={{ gridTemplateColumns: grid, ...(virtual ? { position: "absolute", top: 0, left: 0, right: 0, transform: `translateY(${item.start}px)`, height: ROW_HEIGHT } : {}) }}
              >
                {columns.map((column) => (
                  <div key={column.key} role="cell" className={cn("min-w-0 truncate px-4 py-2.5", column.align === "right" && "text-right tabular-nums")}>
                    {column.render(row)}
                  </div>
                ))}
              </div>
            );
          })}
        </div>
      </div>
      <p className="sr-only">{t("table.rows", { count: sorted.length })}</p>
    </div>
  );
}
