import { Check } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";

import { useProjects } from "../../lib/queries";
import { Button, Card, CardHeader, EmptyState, ErrorState, LoadingState, PageHeader } from "../../ui";
import { readSettings, writeSettings } from "./storage";

/** `/settings` (FE-12): local clone path per repository for IDE deep links. Stored only in this browser. */
export default function SettingsPage() {
  const { t } = useTranslation("ide");
  const projects = useProjects();
  const [paths, setPaths] = useState<Record<string, string>>(() => readSettings().paths);
  const [saved, setSaved] = useState(false);
  const repos = [...new Map((projects.data ?? []).flatMap((p) => p.repos.map((r) => [r.key, r] as const))).values()].sort((a, b) => a.key.localeCompare(b.key));

  const save = () => {
    writeSettings({ paths: Object.fromEntries(Object.entries(paths).filter(([, v]) => v.trim())) });
    setSaved(true);
  };

  return (
    <div className="mx-auto max-w-3xl space-y-6">
      <PageHeader title={t("title")} subtitle={t("subtitle")} />
      <Card>
        <CardHeader title={t("paths.title")} subtitle={t("paths.hint")} />
        {projects.isLoading ? <LoadingState rows={2} /> : null}
        {projects.error ? <ErrorState error={projects.error} /> : null}
        {projects.data && !repos.length ? <EmptyState title={t("paths.empty")} /> : null}
        <div className="space-y-3">
          {repos.map((repo) => (
            <label key={repo.key} className="block">
              <span className="text-small font-semibold text-fg">
                {repo.key} <span className="font-normal text-fg-secondary">· {repo.owner}/{repo.repo}</span>
              </span>
              <input
                value={paths[repo.key] ?? ""}
                onChange={(e) => {
                  setSaved(false);
                  setPaths({ ...paths, [repo.key]: e.target.value });
                }}
                placeholder={t("paths.placeholder")}
                className="mt-1 h-10 w-full rounded-md border border-border bg-surface px-3 font-mono text-small text-fg"
              />
            </label>
          ))}
        </div>
        <div className="mt-4 flex items-center gap-3">
          <Button variant="primary" onClick={save}>
            {t("save")}
          </Button>
          {saved ? (
            <span className="inline-flex items-center gap-1 text-small text-success-text">
              <Check aria-hidden className="size-4" />
              {t("saved")}
            </span>
          ) : null}
        </div>
      </Card>
      <p className="text-caption text-fg-secondary">{t("privacy")}</p>
    </div>
  );
}
