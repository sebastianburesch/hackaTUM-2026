/** Empty, loading and error states – every view has them, never an empty area (Abschnitt 28.13). */
import { AlertTriangle, Hammer, Inbox } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

import { ApiError } from "../lib/api";
import { cn } from "../lib/cn";
import { Button, Card, Skeleton } from "./primitives";

export function EmptyState({ title, body, action, icon }: { title?: ReactNode; body?: ReactNode; action?: ReactNode; icon?: ReactNode }) {
  const { t } = useTranslation();
  return (
    <div className="flex flex-col items-center justify-center gap-3 rounded-md border border-dashed border-border px-6 py-12 text-center">
      <span className="flex size-12 items-center justify-center rounded-full bg-chip text-fg-secondary">{icon ?? <Inbox aria-hidden className="size-6" />}</span>
      <p className="text-h3 text-fg">{title ?? t("state.empty")}</p>
      {body ? <p className="max-w-md text-small text-fg-secondary">{body}</p> : null}
      {action}
    </div>
  );
}

export function ErrorState({ error, onRetry }: { error: unknown; onRetry?: () => void }) {
  const { t } = useTranslation();
  const detail = error instanceof ApiError ? error.problem.detail ?? error.problem.title : error instanceof Error ? error.message : String(error);
  return (
    <div role="alert" className="flex flex-col items-center gap-3 rounded-md border border-danger-text/30 bg-danger-bg px-6 py-10 text-center">
      <AlertTriangle aria-hidden className="size-6 text-danger-text" />
      <p className="text-h3 text-fg">{t("state.error")}</p>
      <p className="max-w-lg text-small text-fg-secondary">{detail}</p>
      {onRetry ? (
        <Button size="sm" onClick={onRetry}>
          {t("state.retry")}
        </Button>
      ) : null}
    </div>
  );
}

export function LoadingState({ rows = 3 }: { rows?: number }) {
  const { t } = useTranslation();
  return (
    <div aria-busy="true" className="space-y-3">
      <span className="sr-only">{t("state.loading")}</span>
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} className="h-16 w-full" />
      ))}
    </div>
  );
}

/** Placeholder every feature shows until its module delivers the real page ("Wird gebaut", Abschnitt 17.3). */
export function FeaturePlaceholder({ module, title, children }: { module: string; title: ReactNode; children?: ReactNode }) {
  const { t } = useTranslation();
  return (
    <div className="space-y-4">
      <PageHeader title={title} />
      <Card>
        <EmptyState icon={<Hammer aria-hidden className="size-6" />} title={t("placeholder.title")} body={t("placeholder.body", { module: module.toUpperCase() })} />
        {children}
      </Card>
    </div>
  );
}

export function PageHeader({ title, subtitle, overline, actions }: { title: ReactNode; subtitle?: ReactNode; overline?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="flex flex-wrap items-end justify-between gap-3">
      <div className="min-w-0">
        {overline ? <p className="text-overline uppercase text-fg-secondary">{overline}</p> : null}
        <h1 className="mt-1 text-h1 text-fg">{title}</h1>
        {subtitle ? <p className="mt-1 text-small text-fg-secondary">{subtitle}</p> : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </div>
  );
}

/** Ring spinner: a quiet track plus a rotating arc in the accent colour. */
export function Spinner({ className, label }: { className?: string; label?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" role={label ? "img" : undefined} aria-label={label} aria-hidden={label ? undefined : true} className={cn("size-5 animate-spin", className)}>
      <circle cx="12" cy="12" r="9.5" className="stroke-border" strokeWidth="3" />
      <path d="M21.5 12a9.5 9.5 0 0 0-9.5-9.5" className="stroke-brand-700" strokeWidth="3" strokeLinecap="round" />
    </svg>
  );
}

/** Small pulsing dot for "live / in progress" status labels. */
export function LiveDot({ className }: { className?: string }) {
  return (
    <span aria-hidden className={cn("relative flex size-2", className)}>
      <span className="absolute inline-flex size-full animate-ping rounded-full bg-brand-700 opacity-50" />
      <span className="relative inline-flex size-2 rounded-full bg-brand-700" />
    </span>
  );
}
