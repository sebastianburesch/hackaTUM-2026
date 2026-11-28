/** Base components on top of shadcn/ui (`./shadcn`): button, card with header, badge, segmented control, toggle. */
import type { CSSProperties, ElementType, HTMLAttributes, ReactNode } from "react";

import { cn } from "../lib/cn";
import { Badge as ShadBadge, Button as ShadButton, Switch, type ButtonProps as ShadButtonProps } from "./shadcn";

const VARIANT = { primary: "primary", brand: "brand", secondary: "secondary", ghost: "link", outline: "outline", plain: "ghost" } as const;

export interface ButtonProps extends Omit<ShadButtonProps, "variant" | "size"> {
  variant?: keyof typeof VARIANT;
  size?: "md" | "sm" | "icon";
}

export function Button({ variant = "secondary", size = "md", ...rest }: ButtonProps) {
  return <ShadButton variant={VARIANT[variant]} size={size} {...rest} />;
}

export function Card({ className, as: Tag = "section", children, ...rest }: HTMLAttributes<HTMLElement> & { as?: ElementType }) {
  return (
    <Tag className={cn("rounded-lg border border-border bg-surface p-5 shadow-xs", className)} {...rest}>
      {children}
    </Tag>
  );
}

export function CardHeader({ title, subtitle, actions }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <header className="mb-4 flex flex-wrap items-start justify-between gap-3">
      <div className="min-w-0">
        <h3 className="text-h3 text-fg">{title}</h3>
        {subtitle ? <p className="mt-0.5 text-small text-fg-secondary">{subtitle}</p> : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </header>
  );
}

export function Badge({ tone = "neutral", className, children, title }: { tone?: "focus" | "warning" | "info" | "success" | "danger" | "neutral" | "outline"; className?: string; children: ReactNode; title?: string }) {
  return (
    <ShadBadge tone={tone} className={className} title={title}>
      {children}
    </ShadBadge>
  );
}

export function Skeleton({ className, style }: { className?: string; style?: CSSProperties }) {
  return <div aria-hidden className={cn("animate-pulse rounded-sm bg-skeleton", className)} style={style} />;
}

export interface SegmentOption<T extends string> {
  value: T;
  label: ReactNode;
  ariaLabel?: string;
}

/** Segmented control in the look of the shadcn tabs list (for view switches that live in the URL). */
export function SegmentedControl<T extends string>({ value, onChange, options, label, size = "md", className }: { value: T; onChange: (value: T) => void; options: SegmentOption<T>[]; label: string; size?: "md" | "sm"; className?: string }) {
  return (
    <div role="group" aria-label={label} className={cn("inline-flex rounded-md bg-track p-1", size === "md" ? "h-10" : "h-8", className)}>
      {options.map((option) => {
        const active = option.value === value;
        return (
          <button
            key={option.value}
            type="button"
            aria-pressed={active}
            aria-label={option.ariaLabel}
            onClick={() => onChange(option.value)}
            className={cn(
              "inline-flex items-center gap-1.5 rounded-sm whitespace-nowrap transition-colors [&_svg]:size-4",
              size === "md" ? "px-3 text-small" : "px-2.5 text-caption",
              active ? "bg-track-active font-semibold text-fg shadow-sm" : "text-fg-secondary hover:text-fg",
            )}
          >
            {option.label}
          </button>
        );
      })}
    </div>
  );
}

export function Toggle({ pressed, onChange, label, className }: { pressed: boolean; onChange: (value: boolean) => void; label: ReactNode; className?: string }) {
  return <Switch checked={pressed} onCheckedChange={onChange} label={label} className={className} />;
}

export function Overline({ children, className }: { children: ReactNode; className?: string }) {
  return <p className={cn("text-overline uppercase text-fg-secondary", className)}>{children}</p>;
}
