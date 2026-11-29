import { useMutation } from "@tanstack/react-query";
import { BookOpen, ChevronDown, ChevronRight, Copy, ExternalLink, Network, Sparkles } from "lucide-react";
import { Suspense, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate } from "react-router";

import { useOptionalAnalysisCtx } from "../../app/analysis-context";
import type { FindingDetailSection } from "../../app/contracts";
import { apiSend, type CodeSpan, type FindingDetail, type Schemas } from "../../lib/api";
import { formatNumber } from "../../lib/format";
import { useFinding } from "../../lib/queries";
import { useDrawerState } from "../../lib/url-state";
import { Badge, Button, CandidateBadge, CodeExcerpt, EffortChip, ErrorState, FactRow, ImpactChip, LoadingState, PermalinkButton, ProvenanceBadge, SeverityIcon } from "../../ui";
import { EgoGraph } from "./EgoGraph";
import { OriginSection } from "./OriginSection";
import { clonePath, IDES, ideUrl, readIdeSettings } from "../../lib/ide";

type Snippet = FindingDetail["snippets"][number];

/**
 * Finding drawer (FE-12, Abschnitt 29): severity, chips, facts, ego graph, code with IDE links, assessment with
 * clickable citations, fix with expected impact, module sections, "Warum?" and the action bar.
 */
export default function FindingDrawer({ fingerprint, analysisId, sections }: { fingerprint: string; analysisId: string; sections: FindingDetailSection[] }) {
  const { t } = useTranslation("finding-drawer");
  const ctx = useOptionalAnalysisCtx();
  const navigate = useNavigate();
  const drawer = useDrawerState();
  const { data, isLoading, error } = useFinding(analysisId, fingerprint);
  const [active, setActive] = useState<string | null>(null);
  const [showMore, setShowMore] = useState(false);
  const [copied, setCopied] = useState(false);
  const suggest = useMutation({ mutationFn: () => apiSend<Schemas["FindingAction"]>("POST", `/analyses/${analysisId}/findings/${fingerprint}/action`) });
  const ide = useMemo(() => readIdeSettings(), []);

  if (isLoading) return <LoadingState />;
  if (error || !data) return <ErrorState error={error} />;
  const { finding } = data;
  const dimensionImpact = finding.impact?.find((i) => i.dimension !== "overall") ?? finding.impact?.[0];
  const overallImpact = finding.impact?.find((i) => i.dimension === "overall");
  const spanKey = (s: CodeSpan) => `${s.repo}:${s.path}:${s.startLine}`;
  const [first, ...rest] = data.snippets;
  const ordered = active ? [...data.snippets].sort((a, b) => Number(spanKey(b.span) === active) - Number(spanKey(a.span) === active)) : data.snippets;
  const visible = showMore ? ordered : ordered.slice(0, 1);
  const extraOccurrences = rest.length + (finding.occurrences?.length ?? 0);
  const base = ctx ? `/projects/${ctx.projectId}/a/${ctx.analysisId}` : null;
  const factById = new Map(finding.facts.map((f, i) => [f.id, i + 1]));

  const openSpan = (path: string, line: number) => {
    const hit = data.snippets.find((s) => s.span.path === path && s.span.startLine <= line && s.span.endLine >= line) ?? data.snippets.find((s) => s.span.path === path);
    if (hit) {
      setActive(spanKey(hit.span));
      setShowMore(true);
    }
  };

  const showInGraph = () => {
    if (!base) return;
    const focus = [...finding.entityIds, ...(finding.edgeIds ?? [])].join(",");
    void navigate(`${base}/architecture?focus=${encodeURIComponent(focus)}&finding=${fingerprint}`);
  };

  const copyLink = () => {
    void navigator.clipboard?.writeText(window.location.href).then(() => setCopied(true));
  };

  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <div className="flex flex-wrap items-center gap-2">
          <SeverityIcon severity={finding.severity} withLabel />
          <ImpactChip impact={dimensionImpact} />
          <EffortChip effort={finding.effort} />
          {finding.isCandidate ? <CandidateBadge /> : null}
          {finding.judgement?.verdict ? <Badge tone={finding.judgement.verdict === "confirmed" ? "success" : "warning"}>{t(`verdict.${finding.judgement.verdict}`)}</Badge> : null}
          {data.rank ? <span className="text-caption text-fg-secondary">{t("rank", { rank: data.rank })}</span> : null}
        </div>
        <h2 className="text-h2 text-fg">{finding.title}</h2>
        <p className="text-body text-fg-secondary">{finding.summary}</p>
      </div>

      <Section title={t("facts")}>
        <ul>
          {finding.facts.map((fact) => (
            <FactRow key={fact.id} fact={fact} onOpenSpan={openSpan} />
          ))}
        </ul>
      </Section>

      {finding.entityIds[0] ? (
        <Section title={t("graph.title")}>
          <EgoGraph analysisId={analysisId} entityId={finding.entityIds[0]} edgeIds={finding.edgeIds ?? []} members={finding.entityIds} onEntity={drawer.openEntity} />
        </Section>
      ) : null}

      <Section title={t("code")} actions={<PermalinkButton url={finding.links?.primary} />}>
        {!first ? <p className="text-small text-fg-secondary">{t("noCode")}</p> : null}
        <div className="space-y-3">
          {visible.map((snippet) => (
            <SnippetBlock key={spanKey(snippet.span)} snippet={snippet} links={finding.links?.spans ?? []} root={clonePath(ide, snippet.span.repo, ctx?.repoKeys ?? [], ctx?.projectId)} settingsHref={base ? `${base}/settings` : "/settings"} />
          ))}
        </div>
        {extraOccurrences > 0 ? (
          <button type="button" onClick={() => setShowMore(!showMore)} aria-expanded={showMore} className="mt-2 inline-flex items-center gap-1 text-small text-link hover:underline">
            {showMore ? <ChevronDown aria-hidden className="size-4" /> : <ChevronRight aria-hidden className="size-4" />}
            {t("moreOccurrences", { count: extraOccurrences })}
          </button>
        ) : null}
        {showMore && finding.occurrences?.length ? (
          <ul className="mt-2 space-y-0.5 font-mono text-caption text-fg-secondary">
            {finding.occurrences.map((o, i) => (
              <li key={i}>
                {o.path}:{o.startLine}
              </li>
            ))}
          </ul>
        ) : null}
      </Section>

      {ctx?.kind !== "system" ? (
        <Section title={t("origin.title")}>
          <OriginSection analysisId={analysisId} fingerprint={fingerprint} />
        </Section>
      ) : null}

      <Section title={t("judgement")}>
        <div className="flex flex-wrap items-center gap-2">
          <ProvenanceBadge provenance={finding.judgement?.provenance ?? "template"} facts={[...new Set(finding.judgement?.claims.flatMap((c) => c.factIds.map((id) => `F${factById.get(id) ?? "?"}`)) ?? [])]} />
          {finding.judgement ? <Badge>{t(`confidence.${finding.judgement.confidence}`)}</Badge> : null}
        </div>
        {finding.judgement ? (
          <div className="mt-2 space-y-1 text-small text-fg">
            {finding.judgement.claims.length ? (
              finding.judgement.claims.map((claim, i) => (
                <p key={i}>
                  {claim.text}{" "}
                  {claim.factIds.map((id) => (
                    <span key={id} title={finding.facts.find((f) => f.id === id)?.label} className="text-caption text-link">
                      [F{factById.get(id) ?? "?"}]
                    </span>
                  ))}
                  {claim.spans.map((s, j) => (
                    <button key={j} type="button" onClick={() => openSpan(s.path, s.startLine)} className="ml-1 text-caption text-link hover:underline">
                      [{s.path.split("/").slice(-1)[0]}:{s.startLine}]
                    </button>
                  ))}
                </p>
              ))
            ) : (
              <p>{finding.judgement.text}</p>
            )}
          </div>
        ) : (
          <p className="mt-2 text-small text-fg-secondary">{t("noJudgement")}</p>
        )}
      </Section>

      {finding.fix ? (
        <Section title={t("fix.title")}>
          <p className="text-small text-fg">
            <span className="font-semibold">{t("fix.pattern")}: </span>
            {t(`pattern.${finding.fix.pattern}`, { defaultValue: finding.fix.pattern })}
          </p>
          <p className="mt-1 text-small text-fg">{finding.fix.text}</p>
          {finding.fix.actions.length ? (
            <ul className="mt-2 list-disc space-y-0.5 pl-5 text-small text-fg">
              {finding.fix.actions.map((a, i) => (
                <li key={i}>
                  <span className="text-fg-secondary">{t(`action.${a.kind}`, { defaultValue: a.kind })}:</span> {a.label}
                </li>
              ))}
            </ul>
          ) : null}
          {finding.impact?.length ? (
            <div className="mt-3 flex flex-wrap items-center gap-3 text-small">
              <span className="text-fg-secondary">{t("fix.impact")}</span>
              {dimensionImpact ? <ImpactChip impact={dimensionImpact} /> : null}
              {overallImpact ? (
                <span className="inline-flex items-center gap-1">
                  {t("fix.overall")}{" "}
                  <span className="font-semibold tabular-nums">
                    {formatNumber(overallImpact.fromScore, 0)} → {formatNumber(overallImpact.toScore, 0)}
                  </span>
                </span>
              ) : null}
            </div>
          ) : null}
        </Section>
      ) : null}

      {sections
        .filter((section) => section.appliesTo(finding))
        .sort((a, b) => a.order - b.order)
        .map((section) => (
          <Suspense key={section.id} fallback={<LoadingState rows={1} />}>
            <section.component finding={finding} analysisId={analysisId} />
          </Suspense>
        ))}

      <Section title={t("why.title")}>
        <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-small">
          <dt className="text-fg-secondary">{t("why.rule")}</dt>
          <dd className="text-fg">
            <code className="font-mono">{finding.ruleId}</code>
            {data.rule ? ` – ${data.rule.oneLiner}` : ""}
          </dd>
          {data.explain ? (
            <>
              <dt className="text-fg-secondary">{t("why.important")}</dt>
              <dd className="text-fg">{data.explain}</dd>
            </>
          ) : null}
          <dt className="text-fg-secondary">{t("why.module")}</dt>
          <dd className="text-fg">{finding.moduleId.toUpperCase()}</dd>
          <dt className="text-fg-secondary">{t("why.tools")}</dt>
          <dd className="text-fg">
            {[...new Set(finding.facts.map((f) => [f.source.tool, f.source.toolVersion].filter(Boolean).join(" ")).filter(Boolean))].join(", ") || "–"}
          </dd>
          {finding.literature.length ? (
            <>
              <dt className="text-fg-secondary">
                <BookOpen aria-hidden className="inline size-3.5" /> {t("why.literature")}
              </dt>
              <dd className="font-mono text-caption text-fg">{finding.literature.join(", ")}</dd>
            </>
          ) : null}
          <dt className="text-fg-secondary">{t("why.confidence")}</dt>
          <dd className="text-fg">{formatNumber(finding.confidence, 2)}</dd>
        </dl>
      </Section>

      <div className="sticky bottom-0 -mx-5 flex flex-wrap gap-2 border-t border-border bg-surface px-5 py-3">
        {base ? (
          <Button size="sm" onClick={showInGraph}>
            <Network aria-hidden />
            {t("actions.showInGraph")}
          </Button>
        ) : null}
        <Button size="sm" onClick={copyLink}>
          <Copy aria-hidden />
          {copied ? t("actions.copied") : t("actions.copyLink")}
        </Button>
        {finding.links?.primary ? (
          <a href={finding.links.primary} target="_blank" rel="noreferrer noopener">
            <Button size="sm">
              <ExternalLink aria-hidden />
              {t("actions.permalink")}
            </Button>
          </a>
        ) : null}
        <Button size="sm" variant="brand" onClick={() => suggest.mutate()} disabled={suggest.isPending || suggest.isSuccess} title="Ask the AI for a concrete action for this finding">
          <Sparkles aria-hidden />
          {suggest.isPending ? "Thinking …" : "Suggest action"}
        </Button>
        {suggest.error ? <p className="w-full text-caption text-danger-text">{suggest.error.message}</p> : null}
        {suggest.data ? (
          <div className="w-full rounded-md border border-border bg-surface-subtle p-3">
            <div className="mb-1 flex items-center gap-2">
              <p className="flex-1 text-small font-semibold text-fg">{suggest.data.title}</p>
              <Badge tone={suggest.data.provenance === "llm" ? "info" : "neutral"}>{suggest.data.provenance === "llm" ? "AI" : "Template"}</Badge>
            </div>
            <ol className="list-decimal space-y-1 pl-5 text-small text-fg">
              {suggest.data.steps.map((step, i) => (
                <li key={i}>{step}</li>
              ))}
            </ol>
          </div>
        ) : null}
      </div>
    </div>
  );
}

function Section({ title, actions, children }: { title: string; actions?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section>
      <div className="mb-2 flex items-center justify-between gap-2">
        <h3 className="text-overline uppercase text-fg-secondary">{title}</h3>
        {actions}
      </div>
      {children}
    </section>
  );
}

function SnippetBlock({ snippet, links, root, settingsHref }: { snippet: Snippet; links: { span: CodeSpan; url: string | null }[]; root: string | null; settingsHref: string }) {
  const { t } = useTranslation("finding-drawer");
  const url = links.find((l) => l.span.path === snippet.span.path && l.span.startLine === snippet.span.startLine)?.url;
  const path = snippet.span.repo ? snippet.span.path.replace(new RegExp(`^${snippet.span.repo}/`), "") : snippet.span.path;
  return (
    <div className="space-y-1">
      <div className="flex flex-wrap items-center gap-2 text-caption">
        <span className="min-w-0 flex-1 truncate font-mono text-fg">
          {snippet.span.repo ? `${snippet.span.repo} › ` : ""}
          {path} · {t("common:code.lines", { start: snippet.span.startLine, end: snippet.span.endLine })}
        </span>
        <PermalinkButton url={url} />
        {root ? (
          IDES.map((ide) => (
            <a key={ide} href={ideUrl(ide, root, path, snippet.span.startLine)} className="font-semibold text-link hover:underline">
              {t(`ide.${ide}`)}
            </a>
          ))
        ) : (
          <Link to={settingsHref} className="text-fg-secondary hover:underline" title={t("ide.setupHint")}>
            {t("ide.setup")}
          </Link>
        )}
      </div>
      <CodeExcerpt
        path={snippet.span.path}
        content={snippet.content}
        firstLine={snippet.firstLine}
        highlight={[snippet.highlight[0] ?? snippet.span.startLine, snippet.highlight[1] ?? snippet.span.endLine]}
        language={snippet.language}
      />
    </div>
  );
}
