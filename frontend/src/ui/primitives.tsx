/** Base components in the style of the reference design (cards, buttons, segmented control, toggle, badge). */
import type { ButtonHTMLAttributes, CSSProperties, ElementType, HTMLAttributes, ReactNode } from "react";

import { cn } from "../lib/cn";

const buttonVariants = {
  primary: "bg-accent-400 text-brand-900 hover:bg-accent-500",
  brand: "bg-brand-700 text-white hover:bg-brand-900",
  secondary: "border border-border bg-surface text-fg hover:bg-surface-subtle",
  ghost: "h-auto px-0 text-link underline-offset-2 hover:underline",
} as const;
const buttonSizes = { md: "h-10 px-4 gap-2 text-body", sm: "h-8 px-3 gap-1.5 text-small", icon: "size-10 justify-center" } as const;

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: keyof typeof buttonVariants;
  size?: keyof typeof buttonSizes;
}

export function Button({ variant = "secondary", size = "md", className, type = "button", ...rest }: ButtonProps) {
  return (
    <button
      type={type}
      className={cn(
        "inline-flex shrink-0 items-center rounded-md font-semibold whitespace-nowrap transition-colors",
        "disabled:pointer-events-none disabled:opacity-50 [&_svg]:size-4 [&_svg]:shrink-0",
        buttonSizes[size],
        buttonVariants[variant],
        className,
      )}
      {...rest}
    />
  );
}

export function Card({ className, as: Tag = "section", children, ...rest }: HTMLAttributes<HTMLElement> & { as?: ElementType }) {
  return (
    <Tag className={cn("card p-5", className)} {...rest}>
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
      {actions ? <div className="flex items-center gap-2">{actions}</div> : null}
    </header>
  );
}

const badgeTones = {
  focus: "bg-accent-400 text-brand-900",
  warning: "bg-warning-bg text-warning-text",
  info: "bg-info-bg text-info-text",
  success: "bg-success-bg text-success-text",
  danger: "bg-danger-bg text-danger-text",
  neutral: "bg-chip text-fg",
} as const;

export function Badge({ tone = "neutral", className, children, title }: { tone?: keyof typeof badgeTones; className?: string; children: ReactNode; title?: string }) {
  return (
    <span
      title={title}
      className={cn(
        "inline-flex h-6 items-center gap-1 rounded-xs px-2 text-caption font-semibold whitespace-nowrap [&_svg]:size-3.5",
        badgeTones[tone],
        className,
      )}
    >
      {children}
    </span>
  );
}

export function Skeleton({ className, style }: { className?: string; style?: CSSProperties }) {
  return <div aria-hidden className={cn("animate-pulse rounded-xs bg-skeleton", className)} style={style} />;
}

export interface SegmentOption<T extends string> {
  value: T;
  label: ReactNode;
  ariaLabel?: string;
}

export function SegmentedControl<T extends string>({
  value,
  onChange,
  options,
  label,
  size = "md",
  className,
}: {
  value: T;
  onChange: (value: T) => void;
  options: SegmentOption<T>[];
  label: string;
  size?: "md" | "sm";
  className?: string;
}) {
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
  return (
    <button type="button" role="switch" aria-checked={pressed} onClick={() => onChange(!pressed)} className={cn("inline-flex items-center gap-2 text-small text-fg", className)}>
      <span className={cn("flex h-5 w-9 shrink-0 items-center rounded-full border px-[2px] transition-colors", pressed ? "border-control-on bg-control-on" : "border-border bg-track")}>
        <span className={cn("size-3.5 rounded-full shadow-sm transition-transform", pressed ? "translate-x-4 bg-white" : "translate-x-0 bg-fg-secondary")} />
      </span>
      {label}
    </button>
  );
}

export function Overline({ children, className }: { children: ReactNode; className?: string }) {
  return <p className={cn("text-overline uppercase text-fg-secondary", className)}>{children}</p>;
}
