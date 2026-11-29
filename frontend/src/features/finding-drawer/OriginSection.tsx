/**
 * Birth certificate of a finding (CCR-0141): when it appeared, in which commit and through which pull request.
 * Loaded on its own (`useFindingOrigin`) so the rest of the drawer never waits; errors stay one muted line.
 * Visual: a small snapshot timeline – last analysed snapshot without the finding, first one with it, and the birth
 * commit (or the candidate commits) placed by date in between.
 */
import { GitCommitHorizontal, GitMerge, GitPullRequest, Info } from "lucide-react";
import { useTranslation } from "react-i18next";

import type { FindingOrigin } from "../../lib/api";
import { cn } from "../../lib/cn";
import { formatDate, shortSha } from "../../lib/format";
import { useFindingOrigin } from "../../lib/queries";
import { Badge, LoadingState } from "../../ui";

type Commit = NonNullable<FindingOrigin["commit"]>;

const CONFIDENCE_TONE = { high: "success", medium: "info", low: "warning" } as const;
const MUTED_STATUSES = new Set(["predates_history", "not_applicable", "unknown"]);

/** `author:ff8d9819fc0e` → `ff8d98` (pseudonym only, never an e-mail). */
const authorLabel = (id: string) => id.replace(/^author:/, "").slice(0, 6);

export function OriginSection({ analysisId, fingerprint }: { analysisId: string; fingerprint: string }) {
  const { t } = useTranslation("finding-drawer");
  const { data, isLoading, error } = useFindingOrigin(analysisId, fingerprint);
  if (isLoading) return <LoadingState rows={1} />;
  if (error || !data) return <p className="text-small text-fg-secondary">{t("origin.failed")}</p>;

  const notes = data.notes ?? [];
  if (MUTED_STATUSES.has(data.status)) {
    return (
      <div className="space-y-2">
        <p className="text-small text-fg-secondary">{t(`origin.status.${data.status}`)}</p>
        {data.window ? <Timeline origin={data} /> : null}
        <Notes notes={notes.filter((n) => n !== "history_derived")} />
      </div>
    );
  }

  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <Badge tone="outline">{t(`origin.status.${data.status}`)}</Badge>
        {data.confidence ? <Badge tone={CONFIDENCE_TONE[data.confidence]}>{t(`origin.confidence.${data.confidence}`)}</Badge> : null}
        {data.method ? <span className="text-caption text-fg-secondary">{t(`origin.method.${data.method}`)}</span> : null}
      </div>

      {data.commit ? (
        <dl className="space-y-2 text-small">
          <CommitRow icon={<GitCommitHorizontal aria-hidden className="size-4" />} label={t("origin.introducedBy")} commit={data.commit} />
          {data.mergeCommit && data.mergeCommit.sha !== data.commit.sha ? (
            <CommitRow icon={<GitMerge aria-hidden className="size-4" />} label={t("origin.mergedIn")} commit={data.mergeCommit} />
          ) : null}
          {data.pr ? (
            <div className="flex items-center gap-2">
              <dt className="sr-only">{t("origin.pr", { number: data.pr.number })}</dt>
              <dd>
                <PrLink pr={data.pr} />
              </dd>
            </div>
          ) : null}
        </dl>
      ) : null}

      {data.window ? <Timeline origin={data} /> : null}

      {data.status === "window" ? <Candidates candidates={data.candidates ?? []} /> : null}

      <Notes notes={notes} />
    </div>
  );
}

function CommitRow({ icon, label, commit }: { icon: React.ReactNode; label: string; commit: Commit }) {
  const { t } = useTranslation("finding-drawer");
  return (
    <div className="flex items-start gap-2">
      <span className="mt-0.5 text-fg-secondary">{icon}</span>
      <div className="min-w-0 flex-1">
        <dt className="text-caption text-fg-secondary">{label}</dt>
        <dd className="flex flex-wrap items-baseline gap-x-2">
          <ShaLink commit={commit} />
          <span className="text-caption text-fg-secondary">{formatDate(commit.date)}</span>
          {commit.authorId ? <span className="text-caption text-fg-secondary">{t("origin.author", { author: authorLabel(commit.authorId) })}</span> : null}
        </dd>
        {commit.subject ? (
          <dd className="truncate text-small text-fg" title={commit.subject}>
            {commit.subject}
          </dd>
        ) : null}
      </div>
    </div>
  );
}

function ShaLink({ commit }: { commit: Commit }) {
  const sha = <code className="font-mono text-small">{shortSha(commit.sha)}</code>;
  return commit.url ? (
    <a href={commit.url} target="_blank" rel="noreferrer noopener" className="text-link hover:underline">
      {sha}
    </a>
  ) : (
    sha
  );
}

function PrLink({ pr }: { pr: NonNullable<FindingOrigin["pr"]> }) {
  const { t } = useTranslation("finding-drawer");
  const label = (
    <>
      <GitPullRequest aria-hidden />
      {t("origin.pr", { number: pr.number })}
    </>
  );
  return pr.url ? (
    <a href={pr.url} target="_blank" rel="noreferrer noopener" className="hover:underline">
      <Badge tone="info">{label}</Badge>
    </a>
  ) : (
    <Badge tone="info">{label}</Badge>
  );
}

/** Snapshot window as a small track: left = last snapshot without the finding, right = first one with it. */
function Timeline({ origin }: { origin: FindingOrigin }) {
  const { t } = useTranslation("finding-drawer");
  const window = origin.window;
  if (!window) return null;
  const [before, after] = window;
  const start = before ? Date.parse(before.date) : null;
  const end = Date.parse(after.date);
  const position = (date: string) => {
    if (start === null || end <= start) return 100;
    return Math.min(100, Math.max(0, ((Date.parse(date) - start) / (end - start)) * 100));
  };
  const markers = origin.commit ? [origin.commit] : (origin.candidates ?? []);
  return (
    <figure className="space-y-1.5" aria-label={t("origin.timeline")}>
      <p className="text-caption text-fg-secondary">
        {before
          ? t("origin.between", { from: shortSha(before.sha), fromDate: formatDate(before.date), to: shortSha(after.sha), toDate: formatDate(after.date) })
          : t("origin.sinceStart", { to: shortSha(after.sha), toDate: formatDate(after.date) })}
      </p>
      <div className="relative mx-1.5 h-4" aria-hidden>
        <div className="absolute inset-x-0 top-1/2 h-0.5 -translate-y-1/2 rounded-full bg-track" />
        {before ? <span className="absolute top-1/2 left-0 size-3 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-surface bg-fg-secondary" /> : null}
        <span className="absolute top-1/2 left-full size-3 -translate-x-1/2 -translate-y-1/2 rounded-full border-2 border-surface bg-danger" />
        {markers.map((c) => (
          <span
            key={c.sha}
            title={`${shortSha(c.sha)} · ${formatDate(c.date)}`}
            style={{ left: `${position(c.date)}%` }}
            className={cn("absolute top-1/2 -translate-x-1/2 -translate-y-1/2 rounded-full bg-brand-700", origin.commit ? "size-2.5 ring-2 ring-brand-700/25" : "size-1.5")}
          />
        ))}
      </div>
      <div className="flex justify-between text-caption text-fg-secondary">
        <span>{before ? t("origin.without") : ""}</span>
        <span>{t("origin.with")}</span>
      </div>
    </figure>
  );
}

function Candidates({ candidates }: { candidates: Commit[] }) {
  const { t } = useTranslation("finding-drawer");
  if (!candidates.length) return <p className="text-caption text-fg-secondary">{t("origin.noCandidates")}</p>;
  return (
    <div>
      <p className="mb-1 text-caption text-fg-secondary">{t("origin.candidates")}</p>
      <ul className="space-y-1">
        {candidates.map((c) => (
          <li key={c.sha} className="flex min-w-0 items-baseline gap-2 text-small">
            <ShaLink commit={c} />
            <span className="shrink-0 text-caption text-fg-secondary">{formatDate(c.date)}</span>
            <span className="truncate text-fg" title={c.subject}>
              {c.subject}
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Notes({ notes }: { notes: string[] }) {
  const { t } = useTranslation("finding-drawer");
  if (!notes.length) return null;
  return (
    <ul className="space-y-1">
      {notes.map((n) => (
        <li key={n} className="flex items-start gap-1.5 text-caption text-fg-secondary">
          <Info aria-hidden className="mt-0.5 size-3.5 shrink-0" />
          {t(`origin.note.${n}`)}
        </li>
      ))}
    </ul>
  );
}
