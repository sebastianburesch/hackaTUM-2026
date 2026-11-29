/**
 * shadcn/ui components (https://ui.shadcn.com): the same building blocks – Radix primitives styled with
 * class-variance-authority and Tailwind – mapped onto the RepoMonitor design tokens instead of shadcn's default
 * palette. Everything in `src/ui` builds on these.
 */
import * as ProgressPrimitive from "@radix-ui/react-progress";
import * as SelectPrimitive from "@radix-ui/react-select";
import * as SeparatorPrimitive from "@radix-ui/react-separator";
import { Slot } from "@radix-ui/react-slot";
import * as SwitchPrimitive from "@radix-ui/react-switch";
import * as TabsPrimitive from "@radix-ui/react-tabs";
import { cva, type VariantProps } from "class-variance-authority";
import { Check, ChevronDown, ChevronLeft, ChevronRight } from "lucide-react";
import type { ComponentProps, HTMLAttributes, ReactNode } from "react";

import { cn } from "../../lib/cn";

// --- Button ------------------------------------------------------------------------------------------------
export const buttonVariants = cva(
  "inline-flex shrink-0 items-center justify-center gap-2 rounded-md font-medium whitespace-nowrap transition-colors disabled:pointer-events-none disabled:opacity-50 [&_svg]:size-4 [&_svg]:shrink-0 focus-visible:outline-none",
  {
    variants: {
      variant: {
        default: "bg-brand-700 text-brand-50 shadow-xs hover:bg-brand-700/90",
        primary: "bg-brand-700 text-brand-50 shadow-xs hover:bg-brand-700/90",
        brand: "bg-brand-700 text-brand-50 shadow-xs hover:bg-brand-700/90",
        secondary: "border border-border bg-surface text-fg shadow-xs hover:bg-surface-subtle",
        outline: "border border-border bg-transparent text-fg shadow-xs hover:bg-surface-subtle",
        ghost: "text-fg hover:bg-surface-subtle",
        link: "h-auto px-0 text-link underline-offset-2 hover:underline",
      },
      size: { md: "h-10 px-4 text-body", sm: "h-8 px-3 text-small", icon: "size-10", "icon-sm": "size-8" },
    },
    defaultVariants: { variant: "secondary", size: "md" },
  },
);

export type ButtonProps = ComponentProps<"button"> & VariantProps<typeof buttonVariants> & { asChild?: boolean };

export function Button({ className, variant, size, asChild = false, type = "button", ...props }: ButtonProps) {
  const Comp = asChild ? Slot : "button";
  return <Comp type={asChild ? undefined : type} className={cn(buttonVariants({ variant, size }), className)} {...props} />;
}

// --- Card --------------------------------------------------------------------------------------------------
export function Card({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("rounded-lg border border-border bg-surface shadow-xs", className)} {...props} />;
}
export function CardHeader({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("flex flex-col gap-1 p-5 pb-3", className)} {...props} />;
}
export function CardTitle({ className, ...props }: HTMLAttributes<HTMLHeadingElement>) {
  return <h3 className={cn("text-h3 text-fg", className)} {...props} />;
}
export function CardDescription({ className, ...props }: HTMLAttributes<HTMLParagraphElement>) {
  return <p className={cn("text-small text-fg-secondary", className)} {...props} />;
}
export function CardContent({ className, ...props }: HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("p-5 pt-0", className)} {...props} />;
}

// --- Badge -------------------------------------------------------------------------------------------------
export const badgeVariants = cva(
  "inline-flex h-6 items-center gap-1 rounded-md border px-2 text-caption font-medium whitespace-nowrap [&_svg]:size-3.5",
  {
    variants: {
      tone: {
        neutral: "border-transparent bg-chip text-fg",
        focus: "border-transparent bg-brand-700 text-brand-50",
        info: "border-border bg-transparent text-fg",
        success: "border-border bg-transparent text-fg",
        warning: "border-border bg-transparent text-fg",
        danger: "border-border bg-transparent text-danger-text",
        outline: "border-border bg-transparent text-fg",
      },
    },
    defaultVariants: { tone: "neutral" },
  },
);
export function Badge({ className, tone, ...props }: HTMLAttributes<HTMLSpanElement> & VariantProps<typeof badgeVariants>) {
  return <span className={cn(badgeVariants({ tone }), className)} {...props} />;
}

// --- Tabs --------------------------------------------------------------------------------------------------
export const Tabs = TabsPrimitive.Root;
export function TabsList({ className, ...props }: ComponentProps<typeof TabsPrimitive.List>) {
  return <TabsPrimitive.List className={cn("inline-flex h-10 items-center rounded-md bg-track p-1", className)} {...props} />;
}
export function TabsTrigger({ className, ...props }: ComponentProps<typeof TabsPrimitive.Trigger>) {
  return (
    <TabsPrimitive.Trigger
      className={cn(
        "inline-flex h-8 items-center gap-1.5 rounded-sm px-3 text-small whitespace-nowrap text-fg-secondary transition-colors hover:text-fg data-[state=active]:bg-track-active data-[state=active]:font-medium data-[state=active]:text-fg data-[state=active]:shadow-xs [&_svg]:size-4",
        className,
      )}
      {...props}
    />
  );
}
export function TabsContent({ className, ...props }: ComponentProps<typeof TabsPrimitive.Content>) {
  return <TabsPrimitive.Content className={cn("mt-4 focus-visible:outline-none", className)} {...props} />;
}

// --- Select ------------------------------------------------------------------------------------------------
export interface SelectOption {
  value: string;
  label: ReactNode;
}
/** shadcn Select, wrapped for the common "label + options" case. */
export function Select({ value, onValueChange, options, label, className }: { value: string; onValueChange: (value: string) => void; options: SelectOption[]; label: string; className?: string }) {
  return (
    <SelectPrimitive.Root value={value} onValueChange={onValueChange}>
      <SelectPrimitive.Trigger
        aria-label={label}
        className={cn("inline-flex h-9 min-w-40 items-center justify-between gap-2 rounded-md border border-border bg-surface px-3 text-small text-fg shadow-xs", className)}
      >
        <SelectPrimitive.Value />
        <SelectPrimitive.Icon>
          <ChevronDown aria-hidden className="size-4 text-fg-secondary" />
        </SelectPrimitive.Icon>
      </SelectPrimitive.Trigger>
      <SelectPrimitive.Portal>
        <SelectPrimitive.Content position="popper" sideOffset={4} className="z-50 max-h-80 min-w-[var(--radix-select-trigger-width)] overflow-hidden rounded-md border border-border bg-surface shadow-md">
          <SelectPrimitive.Viewport className="p-1">
            {options.map((o) => (
              <SelectPrimitive.Item
                key={o.value}
                value={o.value}
                className="relative flex cursor-pointer items-center rounded-sm py-1.5 pr-2 pl-7 text-small text-fg outline-none select-none data-[highlighted]:bg-surface-subtle"
              >
                <SelectPrimitive.ItemIndicator className="absolute left-2">
                  <Check aria-hidden className="size-3.5" />
                </SelectPrimitive.ItemIndicator>
                <SelectPrimitive.ItemText>{o.label}</SelectPrimitive.ItemText>
              </SelectPrimitive.Item>
            ))}
          </SelectPrimitive.Viewport>
        </SelectPrimitive.Content>
      </SelectPrimitive.Portal>
    </SelectPrimitive.Root>
  );
}

// --- Progress, Switch, Separator, Input, Skeleton ---------------------------------------------------------
export function Progress({ value, className, indicatorClassName, label }: { value: number; className?: string; indicatorClassName?: string; label?: string }) {
  const clamped = Math.max(0, Math.min(100, value));
  return (
    <ProgressPrimitive.Root aria-label={label} value={clamped} className={cn("relative h-2 w-full overflow-hidden rounded-full bg-track", className)}>
      <ProgressPrimitive.Indicator className={cn("h-full bg-brand-700 transition-[width] duration-500", indicatorClassName)} style={{ width: `${clamped}%` }} />
    </ProgressPrimitive.Root>
  );
}

export function Switch({ checked, onCheckedChange, label, className }: { checked: boolean; onCheckedChange: (value: boolean) => void; label: ReactNode; className?: string }) {
  return (
    <label className={cn("inline-flex cursor-pointer items-center gap-2 text-small text-fg", className)}>
      <SwitchPrimitive.Root
        checked={checked}
        onCheckedChange={onCheckedChange}
        className="inline-flex h-5 w-9 shrink-0 items-center rounded-full border border-border bg-track px-[2px] transition-colors data-[state=checked]:border-control-on data-[state=checked]:bg-control-on"
      >
        <SwitchPrimitive.Thumb className="block size-3.5 rounded-full bg-fg-secondary shadow-sm transition-transform data-[state=checked]:translate-x-4 data-[state=checked]:bg-brand-50" />
      </SwitchPrimitive.Root>
      {label}
    </label>
  );
}

export function Separator({ className, ...props }: ComponentProps<typeof SeparatorPrimitive.Root>) {
  return <SeparatorPrimitive.Root className={cn("shrink-0 bg-border data-[orientation=horizontal]:h-px data-[orientation=horizontal]:w-full data-[orientation=vertical]:h-full data-[orientation=vertical]:w-px", className)} {...props} />;
}

export function Input({ className, ...props }: ComponentProps<"input">) {
  return <input className={cn("h-9 w-full rounded-md border border-border bg-surface px-3 text-small text-fg shadow-xs placeholder:text-fg-secondary", className)} {...props} />;
}

// --- Table -------------------------------------------------------------------------------------------------
export function Table({ className, ...props }: ComponentProps<"table">) {
  return (
    <div className="relative w-full overflow-x-auto">
      <table className={cn("w-full caption-bottom text-small", className)} {...props} />
    </div>
  );
}
export const TableHeader = (p: ComponentProps<"thead">) => <thead {...p} className={cn("[&_tr]:border-b [&_tr]:border-border", p.className)} />;
export const TableBody = (p: ComponentProps<"tbody">) => <tbody {...p} className={cn("[&_tr:last-child]:border-0", p.className)} />;
export const TableRow = (p: ComponentProps<"tr">) => <tr {...p} className={cn("border-b border-border transition-colors hover:bg-surface-subtle/60", p.className)} />;
export const TableHead = (p: ComponentProps<"th">) => <th {...p} className={cn("h-9 px-3 text-left align-middle text-caption font-medium text-fg-secondary", p.className)} />;
export const TableCell = (p: ComponentProps<"td">) => <td {...p} className={cn("px-3 py-2 align-middle text-fg", p.className)} />;

// --- Pagination --------------------------------------------------------------------------------------------
export function Pagination({ page, pages, onPage, className }: { page: number; pages: number; onPage: (page: number) => void; className?: string }) {
  if (pages <= 1) return null;
  return (
    <nav aria-label="Pagination" className={cn("flex items-center justify-between gap-2 text-caption text-fg-secondary", className)}>
      <span>
        Page {page + 1} of {pages}
      </span>
      <span className="flex gap-1">
        <Button size="icon-sm" variant="outline" aria-label="Previous page" disabled={page === 0} onClick={() => onPage(page - 1)}>
          <ChevronLeft aria-hidden />
        </Button>
        <Button size="icon-sm" variant="outline" aria-label="Next page" disabled={page + 1 >= pages} onClick={() => onPage(page + 1)}>
          <ChevronRight aria-hidden />
        </Button>
      </span>
    </nav>
  );
}
