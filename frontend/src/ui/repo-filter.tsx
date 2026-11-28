/** RepoFilter – in system analyses every repo is available as filter (`?repo=`) [POC: "Whole system"]. */
import { useTranslation } from "react-i18next";

import { useUrlState } from "../lib/url-state";

export function RepoFilter({ repos }: { repos: string[] }) {
  const { t } = useTranslation();
  const [{ repo }, set] = useUrlState(["repo"] as const);
  if (repos.length < 2) return null;
  return (
    <label className="inline-flex items-center gap-2 text-small text-fg-secondary">
      {t("repoFilter.label")}
      <select
        value={repo ?? ""}
        onChange={(e) => set({ repo: e.target.value || null })}
        className="h-8 rounded-sm border border-border bg-surface px-2 text-small text-fg"
      >
        <option value="">{t("repoFilter.all")}</option>
        {repos.map((key) => (
          <option key={key} value={key}>
            {key}
          </option>
        ))}
      </select>
    </label>
  );
}
