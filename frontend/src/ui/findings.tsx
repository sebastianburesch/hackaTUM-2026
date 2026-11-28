/** FindingCard (compact/full) and FactRow – used by overview, findings list, drawer, exports preview. */
import { Info } from "lucide-react";
import { useTranslation } from "react-i18next";

import type { Fact, FindingCardData } from "../lib/api";
import { cn } from "../lib/cn";
import { formatTopPercent } from "../lib/format";
import { WhyPopover } from "./popovers";
import { CandidateBadge, EffortChip, ImpactChip, SeverityIcon } from "./scores";

export function FindingCard({ finding, variant = "compact", onOpen, active = false }: { finding: FindingCardData; variant?: "compact" | "full"; onOpen?: (fingerprint: string) => void; active?: boolean }) {
  const { t } = useTranslation();
  const location = finding.primarySpan ? `${finding.primarySpan.path.split("/").slice(-1)[0]} · ${t("code.line", { start: finding.primarySpan.startLine })}` : null;
  return (
    <button
      type="button"
      onClick={() => onOpen?.(finding.fingerprint)}
      aria-pressed={active}
      className={cn(
        "group flex w-full items-start gap-3 rounded-md border border-border bg-surface p-3 text-left transition-colors hover:bg-surface-subtle",
        active && "border-cyan-400 bg-surface-subtle",
      )}
    >
      {finding.rank ? <span className="mt-0.5 w-5 shrink-0 text-right text-small font-semibold text-fg-secondary tabular-nums">{finding.rank}</span> : null}
      <SeverityIcon severity={finding.severity} />
      <span className="min-w-0 flex-1">
        <span className="block text-small font-semibold text-fg">{finding.title}</span>
        {variant === "full" ? <span className="mt-0.5 block text-small text-fg-secondary">{finding.summary}</span> : null}
        <span className="mt-1.5 flex flex-wrap items-center gap-1.5">
          <ImpactChip impact={finding.impact} />
          <EffortChip effort={finding.effort} />
          {finding.isCandidate ? <CandidateBadge /> : null}
          {location ? <span className="text-caption font-normal text-fg-secondary">{location}</span> : null}
        </span>
      </span>
    </button>
  );
}

export function FactRow({ fact, onOpenSpan }: { fact: Fact; onOpenSpan?: (path: string, line: number) => void }) {
  const percentile = fact.context?.percentileRepo;
  const span = fact.spans?.[0];
  return (
    <li className="flex items-start gap-2 py-1.5 text-small text-fg">
      <span aria-hidden className="mt-2 size-1.5 shrink-0 rounded-full bg-fg-secondary" />
      <span className="min-w-0 flex-1">
        {fact.label}
        {percentile !== null && percentile !== undefined ? <span className="text-fg-secondary"> ({formatTopPercent(percentile)})</span> : null}
        {span && onOpenSpan ? (
          <button type="button" className="ml-2 text-caption text-link hover:underline" onClick={() => onOpenSpan(span.path, span.startLine)}>
            {span.path.split("/").slice(-1)[0]}:{span.startLine}
          </button>
        ) : null}
      </span>
      <WhyPopover metricId={fact.metricId} trigger={<Info aria-hidden className="size-4 text-fg-secondary" />} />
    </li>
  );
}
