/**
 * CodeExcerpt (Shiki, highlighted lines, ±3 context) and PermalinkButton (always the analysed commit).
 * Shiki is loaded lazily on first use so it does not weigh on the initial bundle.
 */
import { ExternalLink } from "lucide-react";
import { useEffect, useState } from "react";
import { useTranslation } from "react-i18next";

import { cn } from "../lib/cn";

const LANGUAGES: Record<string, string> = { java: "java", typescript: "typescript", javascript: "javascript", python: "python", go: "go", kotlin: "kotlin", yaml: "yaml", json: "json", xml: "xml" };

export interface CodeExcerptProps {
  path: string;
  content: string;
  firstLine: number;
  highlight?: [number, number];
  language?: string | null;
  className?: string;
}

export function CodeExcerpt({ path, content, firstLine, highlight, language, className }: CodeExcerptProps) {
  const { t } = useTranslation();
  const [html, setHtml] = useState<string | null>(null);
  const lines = content.split("\n");

  useEffect(() => {
    let cancelled = false;
    const lang = language ? LANGUAGES[language] : undefined;
    if (!lang) return undefined;
    void import("shiki").then(async ({ codeToHtml }) => {
      const rendered = await codeToHtml(content, {
        lang,
        theme: "github-dark",
        transformers: [
          {
            line(node, line) {
              const number = firstLine + line - 1;
              node.properties["data-line"] = String(number);
              if (highlight && number >= highlight[0] && number <= highlight[1]) {
                this.addClassToHast(node, "is-highlighted");
              }
            },
          },
        ],
      });
      if (!cancelled) setHtml(rendered);
    });
    return () => {
      cancelled = true;
    };
  }, [content, firstLine, highlight, language]);

  return (
    <figure className={cn("min-w-0 overflow-hidden rounded-md bg-code-bg text-code-fg", className)}>
      <figcaption className="truncate border-b border-white/10 px-3 py-2 font-mono text-caption">
        {path} · {t("code.lines", { start: firstLine, end: firstLine + lines.length - 1 })}
      </figcaption>
      {html ? (
        <div className="code-excerpt overflow-x-auto py-2 text-small" dangerouslySetInnerHTML={{ __html: html }} />
      ) : (
        <pre className="overflow-x-auto py-2 font-mono text-small leading-relaxed">
          {lines.map((line, index) => {
            const number = firstLine + index;
            const marked = highlight !== undefined && number >= highlight[0] && number <= highlight[1];
            return (
              <code key={number} className={cn("block min-w-full px-3", marked && "bg-code-highlight")}>
                <span className="mr-3 inline-block w-10 text-right text-code-line select-none">{number}</span>
                {line}
              </code>
            );
          })}
        </pre>
      )}
    </figure>
  );
}

export function PermalinkButton({ url }: { url: string | null | undefined }) {
  const { t } = useTranslation();
  if (!url) return null;
  const host = new URL(url).hostname.replace(/^www\./, "");
  return (
    <a href={url} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-1 text-small font-semibold text-link hover:underline">
      {t("code.permalink", { host })}
      <ExternalLink aria-hidden className="size-3.5" />
    </a>
  );
}
