/** Commit link and PR badge – the same facts the drawer's birth certificate shows. */
import { GitPullRequest } from "lucide-react";
import { useTranslation } from "react-i18next";

import { shortSha } from "../../lib/format";
import { Badge } from "../../ui";
import type { OriginCommit } from "./api";

export function CommitLink({ commit }: { commit: OriginCommit }) {
  const sha = <code className="font-mono text-small">{shortSha(commit.sha)}</code>;
  return commit.url ? (
    <a href={commit.url} target="_blank" rel="noreferrer noopener" className="text-link hover:underline" onClick={(e) => e.stopPropagation()}>
      {sha}
    </a>
  ) : (
    sha
  );
}

export function PrBadge({ pr }: { pr: { number: number; url?: string | null } }) {
  const { t } = useTranslation("erosion");
  const badge = (
    <Badge tone="info">
      <GitPullRequest aria-hidden />
      {t("certificate.pr", { number: pr.number })}
    </Badge>
  );
  return pr.url ? (
    <a href={pr.url} target="_blank" rel="noreferrer noopener" onClick={(e) => e.stopPropagation()}>
      {badge}
    </a>
  ) : (
    badge
  );
}
