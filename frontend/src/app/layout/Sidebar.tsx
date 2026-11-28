/** Left navigation in the style of the reference design (navy, 240 px, brand mark, active marker). */
import { FolderKanban } from "lucide-react";
import { useTranslation } from "react-i18next";
import { Link, useLocation } from "react-router";

import { cn } from "../../lib/cn";
import { useOptionalAnalysisCtx } from "../analysis-context";
import type { FeatureNav } from "../contracts";
import { navHref, registry } from "../features";

/** Nav entries that live in the footer block (global settings), like the reference design. */
const FOOTER_KEYS = new Set(["settings", "admin"]);

export function BrandMark() {
  return (
    <span aria-hidden className="flex size-8 shrink-0 items-end justify-center gap-[3px] rounded-md bg-accent-400 pb-[7px]">
      <span className="h-2 w-[4px] rounded-[1px] bg-brand-900" />
      <span className="h-3 w-[4px] rounded-[1px] bg-brand-900" />
      <span className="h-[18px] w-[4px] rounded-[1px] bg-brand-900" />
    </span>
  );
}

function NavItem({ label, href, icon: Icon, active }: { label: string; href: string; icon: FeatureNav["icon"]; active: boolean }) {
  return (
    <Link
      to={href}
      aria-current={active ? "page" : undefined}
      className={cn(
        "flex h-10 items-center gap-3 rounded-md px-3 text-body whitespace-nowrap transition-colors",
        active ? "bg-nav-active font-semibold text-white" : "text-nav-fg hover:bg-nav-hover hover:text-white",
      )}
    >
      <Icon aria-hidden strokeWidth={1.75} className={cn("size-[18px] shrink-0", active ? "text-accent-400" : "text-nav-muted")} />
      <span className="flex-1">{label}</span>
      {active ? <span aria-hidden className="size-1.5 rounded-full bg-accent-400" /> : null}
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
  const main = entries.filter((e) => !FOOTER_KEYS.has(e.nav.key));
  const footer = entries.filter((e) => FOOTER_KEYS.has(e.nav.key));

  return (
    <aside className="flex w-full shrink-0 flex-col bg-nav text-nav-fg lg:sticky lg:top-0 lg:h-screen lg:w-60">
      <Link to="/" className="flex h-16 items-center gap-3 px-5">
        <BrandMark />
        <div className="leading-tight">
          <div className="text-body font-semibold text-white">{t("product")}</div>
          <div className="text-caption font-normal text-nav-muted">{t("tagline")}</div>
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
      {footer.length ? (
        <div className="hidden border-t border-white/10 px-3 py-4 lg:block">
          <ul className="space-y-1">
            {footer.map(({ nav, href }) => (
              <li key={nav.key}>
                <NavItem label={t(nav.labelKey)} href={href} icon={nav.icon} active={isActive(pathname, href, false)} />
              </li>
            ))}
          </ul>
        </div>
      ) : null}
    </aside>
  );
}
