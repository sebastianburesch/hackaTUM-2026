/**
 * Left navigation. Inside a project every entry – including Settings and Compare – stays below
 * `/projects/:pid/a/:aid`, so the analysis navigation never disappears. Outside a project the sidebar
 * shows the projects and the global settings.
 */
import { FolderKanban, Settings } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Link, useLocation } from "react-router";

import { cn } from "../../lib/cn";
import { useOptionalAnalysisCtx } from "../analysis-context";
import type { FeatureNav } from "../contracts";
import { navHref, registry } from "../features";

export function BrandMark({ className }: { className?: string }) {
  return <img src="/android-chrome-192x192.png" alt="" aria-hidden className={cn("size-8 shrink-0 rounded-md", className)} />;
}

function NavItem({ label, href, icon: Icon, active }: { label: string; href: string; icon: FeatureNav["icon"]; active: boolean }) {
  return (
    <Link
      to={href}
      aria-current={active ? "page" : undefined}
      className={cn(
        "flex h-10 items-center gap-3 rounded-md px-3 text-body whitespace-nowrap transition-colors",
        active ? "bg-nav-active font-medium text-fg" : "text-nav-fg hover:bg-nav-hover hover:text-fg",
      )}
    >
      <Icon aria-hidden strokeWidth={1.75} className={cn("size-[18px] shrink-0", active ? "text-brand-700" : "text-nav-muted")} />
      <span className="flex-1">{label}</span>
      {active ? <span aria-hidden className="size-1.5 rounded-full bg-brand-700" /> : null}
    </Link>
  );
}

function isActive(pathname: string, href: string, exact: boolean): boolean {
  if (exact) return pathname === href || pathname === `${href}/`;
  return pathname === href || pathname.startsWith(`${href}/`);
}

export function Sidebar() {
  const { t } = useTranslation();
  const { pathname } = useLocation();
  const ctx = useOptionalAnalysisCtx();
  const params = { pid: ctx?.projectId, aid: ctx?.analysisId };

  const entries = registry.nav
    .filter((nav) => !nav.when || (ctx !== null && nav.when(ctx)))
    .flatMap((nav) => {
      const href = navHref(nav, params);
      return href ? [{ nav, href }] : [];
    });
  const main = entries.filter((e) => !e.nav.footer);
  const footer = entries.filter((e) => e.nav.footer);

  return (
    <aside className="flex w-full shrink-0 flex-col border-border bg-nav text-nav-fg lg:sticky lg:border-r lg:top-0 lg:h-screen lg:w-60">
      <Link to="/" className="flex h-16 items-center gap-3 px-5">
        <BrandMark />
        <div className="leading-tight">
          <div className="text-body font-semibold text-fg">{t("product")}</div>
          <div className="text-caption font-normal text-nav-muted">{ctx?.project?.name ?? t("tagline")}</div>
        </div>
      </Link>
      <nav aria-label={t("nav.section")} className="px-3 pb-3 lg:flex-1 lg:overflow-y-auto lg:pt-4">
        <ul className="mb-3 flex gap-1 overflow-x-auto lg:flex-col lg:overflow-visible">
          <li className="shrink-0">
            <NavItem label={t("nav.projects")} href="/" icon={FolderKanban} active={pathname === "/" || pathname.startsWith("/projects/new")} />
          </li>
        </ul>
        {main.length ? <div className="text-overline mb-2 hidden px-3 uppercase text-nav-muted lg:block">{t("nav.section")}</div> : null}
        <ul className="flex gap-1 overflow-x-auto lg:flex-col lg:overflow-visible">
          {main.map(({ nav, href }) => (
            <li key={nav.key} className="shrink-0">
              <NavItem label={t(nav.labelKey)} href={href} icon={nav.icon} active={isActive(pathname, href, nav.to === "")} />
            </li>
          ))}
        </ul>
      </nav>
      <div className="border-t border-border px-3 py-4">
        <ul className="flex gap-1 lg:flex-col">
          {footer.length ? (
            footer.map(({ nav, href }) => (
              <li key={nav.key}>
                <NavItem label={t(nav.labelKey)} href={href} icon={nav.icon} active={isActive(pathname, href, false)} />
              </li>
            ))
          ) : (
            <li>
              <NavItem label={t("nav.settings")} href="/settings" icon={Settings} active={pathname === "/settings"} />
            </li>
          )}
        </ul>
      </div>
    </aside>
  );
}
