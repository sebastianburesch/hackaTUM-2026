import { Suspense } from "react";
import { useTranslation } from "react-i18next";

import type { FindingDetailSection } from "../../app/contracts";
import { useFinding } from "../../lib/queries";
import { CandidateBadge, CodeExcerpt, EffortChip, ErrorState, FactRow, ImpactChip, LoadingState, PermalinkButton, ProvenanceBadge, SeverityIcon } from "../../ui";

/** Minimal finding drawer (backbone version): title, summary, facts, code with highlighted lines, permalink,
 * judgement, module sections. FE-12 builds the full layout (graph, IDE links, "Warum?"). */
export default function FindingDrawer({ fingerprint, analysisId, sections }: { fingerprint: string; analysisId: string; sections: FindingDetailSection[] }) {
  const { t } = useTranslation("finding-drawer");
  const { data, isLoading, error } = useFinding(analysisId, fingerprint);
  if (isLoading) return <LoadingState />;
  if (error || !data) return <ErrorState error={error} />;
  const { finding } = data;
  const mainImpact = finding.impact?.find((i) => i.dimension !== "overall") ?? finding.impact?.[0];
  return (
    <div className="space-y-5">
      <div className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <SeverityIcon severity={finding.severity} withLabel />
          <ImpactChip impact={mainImpact} />
          <EffortChip effort={finding.effort} />
          {finding.isCandidate ? <CandidateBadge /> : null}
        </div>
        <h2 className="text-h2 text-fg">{finding.title}</h2>
        <p className="text-body text-fg-secondary">{finding.summary}</p>
      </div>
      <section>
        <h3 className="text-overline uppercase text-fg-secondary">{t("facts")}</h3>
        <ul>
          {finding.facts.map((fact) => (
            <FactRow key={fact.id} fact={fact} />
          ))}
        </ul>
      </section>
      <section className="space-y-3">
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-overline uppercase text-fg-secondary">{t("code")}</h3>
          <PermalinkButton url={finding.links?.primary} />
        </div>
        {data.snippets.map((snippet) => (
          <CodeExcerpt
            key={`${snippet.span.path}:${snippet.span.startLine}`}
            path={snippet.span.path}
            content={snippet.content}
            firstLine={snippet.firstLine}
            highlight={[snippet.highlight[0] ?? snippet.span.startLine, snippet.highlight[1] ?? snippet.span.endLine]}
            language={snippet.language}
          />
        ))}
      </section>
      <section>
        <h3 className="text-overline uppercase text-fg-secondary">{t("judgement")}</h3>
        <div className="mt-2 flex flex-wrap items-center gap-2">
          <ProvenanceBadge provenance={finding.judgement?.provenance ?? "template"} />
        </div>
        {finding.fix ? <p className="mt-2 text-small text-fg">{finding.fix.text}</p> : null}
      </section>
      {sections
        .filter((section) => section.appliesTo(finding))
        .sort((a, b) => a.order - b.order)
        .map((section) => (
          <Suspense key={section.id} fallback={<LoadingState rows={1} />}>
            <section.component finding={finding} analysisId={analysisId} />
          </Suspense>
        ))}
    </div>
  );
}
