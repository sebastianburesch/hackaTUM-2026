/** Sticky top bar in the style of the reference design: search (Ctrl+K), repo filter, stub marker, commit,
 * language and theme toggles. */
import { FlaskConical, GitCommitHorizontal, Languages, Moon, Search, Sun } from "lucide-react";
import { useTranslation } from "react-i18next";

import { useTheme } from "../../lib/theme";
import { Badge, Button, RepoFilter } from "../../ui";
import { useOptionalAnalysisCtx } from "../analysis-context";

const isMac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform);

export function Topbar({ onOpenPalette }: { onOpenPalette: () => void }) {
  const { t, i18n } = useTranslation();
  const [theme, setTheme] = useTheme();
  const ctx = useOptionalAnalysisCtx();
  const summary = ctx?.analysis.summary as { stubbed?: boolean } | null | undefined;
  const sha = ctx?.analysis.commitSha;
  const nextLang = i18n.language.startsWith("de") ? "en" : "de";

  const switchLanguage = () => {
    void i18n.changeLanguage(nextLang);
    document.documentElement.lang = nextLang;
    try {
      localStorage.setItem("reposcope-lang", nextLang);
    } catch {
      /* private mode */
    }
  };

  return (
    <header className="sticky top-0 z-30 border-b border-border bg-surface">
      <div className="mx-auto flex max-w-[1440px] flex-wrap items-center gap-3 px-4 py-3 sm:px-8">
        <button
          type="button"
          onClick={onOpenPalette}
          className="relative flex h-10 min-w-[220px] flex-1 basis-[260px] items-center rounded-md border border-border bg-surface pr-14 pl-9 text-left text-body text-fg-secondary sm:max-w-[380px]"
        >
          <Search aria-hidden className="pointer-events-none absolute left-3 size-4 text-fg-secondary" />
          {t("topbar.search")}
          <kbd className="pointer-events-none absolute right-2 rounded-xs border border-border bg-surface-subtle px-1.5 text-caption text-fg-secondary">
            {isMac ? "⌘K" : t("topbar.searchShortcut")}
          </kbd>
        </button>
        <div className="flex flex-wrap items-center gap-3 lg:ml-auto">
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
          <Button variant="secondary" size="icon" aria-label={`${t("topbar.language")}: ${nextLang.toUpperCase()}`} onClick={switchLanguage}>
            <Languages aria-hidden />
          </Button>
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
