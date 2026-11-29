/**
 * CodeViewer – shows the code of a file (or a line range) of the analysed commit with links to the hosting
 * provider (permalink with the commit SHA) and to the local IDE (when a clone path is set in the settings).
 */
import { useQuery } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";
import { Link } from "react-router";

import { apiGet, type Schemas } from "../lib/api";
import { clonePath, IDES, ideUrl, readIdeSettings } from "../lib/ide";
import { CodeExcerpt } from "./code";
import { DrawerShell } from "./drawer";
import { Button } from "./primitives";
import { ErrorState, LoadingState } from "./states";

type FileOut = Schemas["FileOut"];
type SnippetOut = Schemas["SnippetOut"];

const IDE_LABEL = { vscode: "VS Code", cursor: "Cursor", idea: "IntelliJ" } as const;

export interface RepoLocation {
  host: string;
  owner: string;
  repo: string;
}

/** Permalink to the file at the analysed commit (GitHub/GitLab style URLs). */
export function permalink(location: RepoLocation | undefined, sha: string, path: string, start?: number, end?: number): string | null {
  if (!location) return null;
  const lines = start ? (location.host.includes("gitlab") ? `#L${start}${end ? `-${end}` : ""}` : `#L${start}${end && end !== start ? `-L${end}` : ""}`) : "";
  const blob = location.host.includes("gitlab") ? "-/blob" : "blob";
  return `https://${location.host}/${location.owner}/${location.repo}/${blob}/${sha}/${path}${lines}`;
}

export function CodeViewer({
  analysisId,
  path,
  repo = "",
  start,
  end,
  location,
  repoKeys,
  settingsHref,
  projectId,
}: {
  analysisId: string;
  path: string;
  repo?: string;
  start?: number;
  end?: number;
  location?: RepoLocation;
  repoKeys: string[];
  settingsHref: string;
  projectId?: string;
}) {
  const ranged = start !== undefined && end !== undefined;
  const { data, isLoading, error } = useQuery<FileOut | SnippetOut>({
    queryKey: ["code", analysisId, repo, path, start, end],
    queryFn: () =>
      ranged
        ? apiGet<SnippetOut>(`/analyses/${analysisId}/snippet`, { path, repo, start, end: Math.min(end, start + 199) })
        : apiGet<FileOut>(`/analyses/${analysisId}/file`, { path, repo }),
    staleTime: Number.POSITIVE_INFINITY,
    retry: false,
  });
  const root = clonePath(readIdeSettings(), repo, repoKeys, projectId);
  const url = data ? permalink(location, data.commitSha, path, start, end) : null;
  const firstLine = ranged && data && "startLine" in data ? (data as SnippetOut).startLine : 1;
  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center gap-2 text-caption">
        <code className="min-w-0 flex-1 truncate font-mono text-fg" title={path}>
          {repo ? `${repo} › ` : ""}
          {path}
          {start ? `:${start}` : ""}
        </code>
        {url ? (
          <Button size="sm" variant="secondary" asChild>
            <a href={url} target="_blank" rel="noreferrer noopener">
              <ExternalLink aria-hidden />
              Open on {location?.host.includes("gitlab") ? "GitLab" : "GitHub"}
            </a>
          </Button>
        ) : null}
        {root ? (
          IDES.map((ide) => (
            <Button key={ide} size="sm" variant="secondary" asChild>
              <a href={ideUrl(ide, root, path, start ?? 1)}>{IDE_LABEL[ide]}</a>
            </Button>
          ))
        ) : (
          <Link to={settingsHref} className="text-fg-secondary underline-offset-2 hover:underline" title="Set the local clone path to open files in your IDE">
            Set up IDE links
          </Link>
        )}
      </div>
      {isLoading ? <LoadingState rows={3} /> : null}
      {error ? <ErrorState error={error} /> : null}
      {data ? (
        <div className="max-h-[70vh] overflow-auto rounded-md border border-border">
          <CodeExcerpt path={path} content={data.content} firstLine={firstLine} highlight={start && end ? [start, end] : [0, -1]} language={data.language ?? null} />
        </div>
      ) : null}
    </div>
  );
}

export interface CodeTarget {
  path: string;
  repo?: string;
  start?: number;
  end?: number;
  title?: string;
}

/** Side panel showing the code of `target` (null = closed). */
export function CodeDrawer({ target, onClose, analysisId, locations, repoKeys, settingsHref, projectId }: { target: CodeTarget | null; onClose: () => void; analysisId: string; locations: Record<string, RepoLocation>; repoKeys: string[]; settingsHref: string; projectId?: string }) {
  const repo = target?.repo ?? "";
  const location = locations[repo] ?? (repoKeys.length <= 1 ? Object.values(locations)[0] : undefined);
  return (
    <DrawerShell open={target !== null} onClose={onClose} title={target?.title ?? target?.path.split("/").slice(-1)[0] ?? ""}>
      {target ? <CodeViewer analysisId={analysisId} path={target.path} repo={repo} start={target.start} end={target.end} location={location} repoKeys={repoKeys} settingsHref={settingsHref} projectId={projectId} /> : null}
    </DrawerShell>
  );
}
