/**
 * Life line of one erosion: the comparison period before (shaded), the moment the break appeared, growth steps and
 * every bug fix since – tall red ticks had to change both sides, short grey ticks only one. The pattern reads at a
 * glance: few ticks before, many red ticks after means bug fixes keep having to work across the break.
 */
import { useTranslation } from "react-i18next";

import { cn } from "../../lib/cn";
import { formatDate, shortSha } from "../../lib/format";
import type { Timeline } from "./story";

export function LifeLine({ timeline, size = "lg" }: { timeline: Timeline; size?: "sm" | "lg" }) {
  const { t } = useTranslation("erosion");
  const lg = size === "lg";
  return (
    <figure aria-label={t("timeline.title")} className={cn(lg ? "space-y-2" : "")}>
      <div className={cn("relative", lg ? "mx-2 h-24" : "h-6")}>
        {/* comparison period before the break */}
        <div className="absolute inset-y-0 left-0 rounded-sm bg-surface-subtle" style={{ width: `${timeline.beforeEnd}%` }}>
          {lg && timeline.beforeEnd > 12 ? <span className="absolute top-1 left-2 text-caption text-fg-secondary">{t("timeline.before")}</span> : null}
        </div>
        {/* axis */}
        <div className={cn("absolute inset-x-0 h-px bg-border", lg ? "bottom-6" : "bottom-1")} />
        {/* bug fixes */}
        {timeline.ticks.map((tick) => (
          <span
            key={tick.commit.sha}
            title={`${formatDate(tick.commit.date)} · ${shortSha(tick.commit.sha)} · ${tick.commit.subject}`}
            style={{ left: `${tick.at}%` }}
            className={cn(
              "absolute -translate-x-1/2 rounded-full",
              lg ? "bottom-6 w-1" : "bottom-1 w-0.5",
              tick.boundary ? cn("bg-danger", lg ? "h-12" : "h-4") : cn("bg-fg-secondary/40", lg ? "h-5" : "h-2"),
            )}
          />
        ))}
        {/* birth and growth */}
        {timeline.markers.map((m) => (
          <span key={`${m.kind}-${m.date}`} style={{ left: `${m.at}%` }} className={cn("absolute -translate-x-1/2", lg ? "bottom-[1.1rem]" : "bottom-0")}>
            <span
              title={`${m.kind === "birth" ? t("timeline.appeared") : t("timeline.grew", { label: m.label })} · ${formatDate(m.date)}`}
              className={cn(
                "block border-2 border-surface",
                m.kind === "birth" ? cn("rotate-45 bg-brand-700", lg ? "size-3.5" : "size-2.5") : cn("rounded-full bg-chart-4", lg ? "size-3" : "size-2"),
              )}
            />
            {lg ? (
              <span className={cn("absolute bottom-16 left-1/2 -translate-x-1/2 whitespace-nowrap text-caption font-semibold", m.kind === "birth" ? "text-brand-700" : "text-fg-secondary")}>
                {m.kind === "birth" ? t("timeline.appeared") : t("timeline.grew", { label: m.label })}
              </span>
            ) : null}
          </span>
        ))}
        {/* years */}
        {lg
          ? timeline.years.map((y) => (
              <span key={y.label} style={{ left: `${y.at}%` }} className="absolute bottom-0 -translate-x-1/2 text-caption text-fg-secondary tabular-nums">
                {y.label}
              </span>
            ))
          : null}
      </div>
      {lg ? (
        <figcaption className="flex flex-wrap gap-x-4 gap-y-1 text-caption text-fg-secondary">
          <Legend swatch="h-3 w-1 rounded-full bg-danger" label={t("timeline.legendBoundary")} />
          <Legend swatch="h-2 w-1 rounded-full bg-fg-secondary/40" label={t("timeline.legendOneSided")} />
          <Legend swatch="size-2.5 rotate-45 bg-brand-700" label={t("timeline.legendAppeared")} />
          <Legend swatch="size-2.5 rounded-full bg-chart-4" label={t("timeline.legendGrew")} />
          <Legend swatch="h-3 w-4 rounded-sm bg-surface-subtle border border-border" label={t("timeline.before")} />
        </figcaption>
      ) : null}
    </figure>
  );
}

function Legend({ swatch, label }: { swatch: string; label: string }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <span aria-hidden className={cn("inline-block", swatch)} />
      {label}
    </span>
  );
}
