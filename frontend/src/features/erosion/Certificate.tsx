/** Compact birth certificate (same facts as the drawer's "Birth certificate": commit, date, PR, status, confidence). */
import { GitCommitHorizontal, GitPullRequest } from "lucide-react";
import { useTranslation } from "react-i18next";

import { formatDate, shortSha } from "../../lib/format";
import { Badge } from "../../ui";
import type { Certificate as CertificateData, OriginCommit } from "./api";

const TONE = { high: "success", medium: "info", low: "warning" } as const;

export function CommitLink({ commit }: { commit: OriginCommit }) {
  const sha = <code className="font-mono text-small">{shortSha(commit.sha)}</code>;
  return commit.url ? (
    <a href={commit.url} target="_blank" rel="noreferrer noopener" className="text-link hover:underline">
      {sha}
    </a>
  ) : (
    sha
  );
}

export function PrBadge({ pr }: { pr: NonNullable<CertificateData["pr"]> }) {
  const { t } = useTranslation("erosion");
  const badge = (
    <Badge tone="info">
      <GitPullRequest aria-hidden />
      {t("certificate.pr", { number: pr.number })}
    </Badge>
  );
  return pr.url ? (
    <a href={pr.url} target="_blank" rel="noreferrer noopener">
      {badge}
    </a>
  ) : (
    badge
  );
}

export function Certificate({ title, data }: { title: string; data: CertificateData }) {
  const { t } = useTranslation("erosion");
  const window = data.window;
  return (
    <div className="space-y-2 rounded-md border border-border p-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h4 className="text-overline uppercase text-fg-secondary">{title}</h4>
        <span className="flex flex-wrap gap-1.5">
          <Badge tone="outline">{t(`certificate.status.${data.status}`)}</Badge>
          {data.confidence ? <Badge tone={TONE[data.confidence]}>{t(`certificate.confidence.${data.confidence}`)}</Badge> : null}
        </span>
      </div>
      {data.commit ? (
        <div className="space-y-1">
          <p className="flex flex-wrap items-baseline gap-2">
            <GitCommitHorizontal aria-hidden className="size-4 self-center text-fg-secondary" />
            <CommitLink commit={data.commit} />
            <span className="text-caption text-fg-secondary">{formatDate(data.commit.date)}</span>
            {data.pr ? <PrBadge pr={data.pr} /> : null}
          </p>
          {data.commit.subject ? (
            <p className="truncate text-small text-fg" title={data.commit.subject}>
              {data.commit.subject}
            </p>
          ) : null}
        </div>
      ) : window ? (
        <p className="text-small text-fg-secondary">
          {t("certificate.between", { from: window[0] ? formatDate(window[0].date) : "–", to: formatDate(window[1].date) })}
        </p>
      ) : null}
    </div>
  );
}
