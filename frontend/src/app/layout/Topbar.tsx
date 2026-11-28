/** Sticky top bar: project / analysis context, repo filter, stub marker, commit and theme toggle. */
import { FlaskConical, GitCommitHorizontal, Moon, Sun } from "lucide-react";
import { useTranslation } from "react-i18next";

import { useTheme } from "../../lib/theme";
import { Badge, Button, RepoFilter } from "../../ui";
import { useOptionalAnalysisCtx } from "../analysis-context";

export function Topbar() {
  const { t } = useTranslation();
  const [theme, setTheme] = useTheme();
  const ctx = useOptionalAnalysisCtx();
  const summary = ctx?.analysis.summary as { stubbed?: boolean } | null | undefined;
  const sha = ctx?.analysis.commitSha;

  return (
    <header className="sticky top-0 z-30 border-b border-border bg-surface">
      <div className="mx-auto flex h-16 max-w-[1440px] flex-wrap items-center gap-3 px-4 sm:px-8">
        <div className="min-w-0 flex-1">
          {ctx ? (
            <p className="truncate text-body font-semibold text-fg">
              {ctx.project?.name ?? "Project"}
              {ctx.analysis.repoKey ? <span className="ml-2 font-normal text-fg-secondary">· {ctx.analysis.repoKey}</span> : null}
            </p>
          ) : null}
        </div>
        <div className="flex flex-wrap items-center gap-3">
          {ctx ? <RepoFilter repos={ctx.repoKeys} /> : null}
          {summary?.stubbed ? (
            <Badge tone="warning" title={t("topbar.stubbedHint")}>
              <FlaskConical aria-hidden />
              {t("topbar.stubbed")}
            </Badge>
          ) : null}
          {sha ? (
            <span className="inline-flex items-center gap-1.5 text-small text-fg-secondary" title={sha}>
              <GitCommitHorizontal aria-hidden className="size-4" />
              <span className="sr-only">{t("topbar.commit")}</span>
              <code className="font-mono">{sha.slice(0, 8)}</code>
            </span>
          ) : null}
          <Button
            variant="secondary"
            size="icon"
            aria-label={`${t("topbar.theme.label")}: ${theme === "dark" ? t("topbar.theme.light") : t("topbar.theme.dark")}`}
            onClick={() => setTheme(theme === "dark" ? "light" : "dark")}
          >
            {theme === "dark" ? <Sun aria-hidden /> : <Moon aria-hidden />}
          </Button>
        </div>
      </div>
    </header>
  );
}
