import { clsx, type ClassValue } from "clsx";
import { extendTailwindMerge } from "tailwind-merge";

/**
 * tailwind-merge must know the design-token font sizes (`text-h1`, `text-display`, …). Without this it treats
 * them as text *colours* and silently drops them when a colour class (`text-fg`, `text-grade-c`) follows.
 */
const twMerge = extendTailwindMerge({
  extend: {
    classGroups: {
      "font-size": [{ text: ["display", "kpi", "h1", "h2", "h3", "body", "small", "caption", "overline"] }],
    },
  },
});

/** Merge class names; later Tailwind utilities win over earlier ones. */
export function cn(...inputs: ClassValue[]): string {
  return twMerge(clsx(inputs));
}
