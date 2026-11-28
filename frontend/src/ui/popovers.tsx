/**
 * WhyPopover – explanation card per metric (name, one sentence, formula, source, threshold, why important)
 * [POC: Info.tsx] – and GlossaryTerm (tooltip glossary from level 2 on, Abschnitt 28.6).
 * The metric catalog comes from the analysis' methodology view (shared via MetricCatalogContext).
 */
import * as Popover from "@radix-ui/react-popover";
import * as Tooltip from "@radix-ui/react-tooltip";
import { createContext, useContext, type ReactNode } from "react";
import { useTranslation } from "react-i18next";

import type { Schemas } from "../lib/api";

export type MetricDef = Schemas["MetricDef"];

export const MetricCatalogContext = createContext<Record<string, MetricDef>>({});

export function WhyPopover({ metricId, trigger }: { metricId: string; trigger: ReactNode }) {
  const { t } = useTranslation();
  const metric = useContext(MetricCatalogContext)[metricId];
  return (
    <Popover.Root>
      <Popover.Trigger aria-label={`${t("why.title")} ${metric?.name ?? metricId}`} className="rounded-xs">
        {trigger}
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content sideOffset={6} className="z-50 w-80 rounded-lg border border-border bg-surface p-4 text-small text-fg shadow-md">
          <p className="text-h3">{metric?.name ?? metricId}</p>
          {metric ? (
            <>
              <p className="mt-1 text-fg-secondary">{metric.oneLiner}</p>
              <p className="mt-2">{metric.definition}</p>
              {metric.formula ? (
                <p className="mt-2 text-caption">
                  <span className="font-semibold">{t("why.formula")}: </span>
                  <code className="font-mono">{metric.formula}</code>
                </p>
              ) : null}
              {metric.literature?.length ? (
                <p className="mt-1 text-caption">
                  <span className="font-semibold">{t("why.source")}: </span>
                  {metric.literature.join(", ")}
                </p>
              ) : null}
              {metric.whyImportant ? (
                <p className="mt-1 text-caption">
                  <span className="font-semibold">{t("why.important")}: </span>
                  {metric.whyImportant}
                </p>
              ) : null}
            </>
          ) : null}
          <Popover.Arrow className="fill-surface" />
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

export function GlossaryTerm({ term, children }: { term: string; children: ReactNode }) {
  return (
    <Tooltip.Provider delayDuration={200}>
      <Tooltip.Root>
        <Tooltip.Trigger asChild>
          <span className="cursor-help underline decoration-dotted underline-offset-2">{children}</span>
        </Tooltip.Trigger>
        <Tooltip.Portal>
          <Tooltip.Content sideOffset={4} className="z-50 max-w-xs rounded-md bg-tooltip-bg px-3 py-2 text-caption text-tooltip-fg shadow-md">
            {term}
            <Tooltip.Arrow className="fill-tooltip-bg" />
          </Tooltip.Content>
        </Tooltip.Portal>
      </Tooltip.Root>
    </Tooltip.Provider>
  );
}
