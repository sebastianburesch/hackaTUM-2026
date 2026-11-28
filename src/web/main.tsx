import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { Activity, Blocks, Code2, Download, GitFork, ScanLine } from "lucide-react";
import type { RepoSpec } from "../model";
import type { RankingInput } from "../server/ranking-input";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { RankingCandidates } from "./ranking";

async function request<T>(path: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(path, { signal });
  if (!response.ok) throw new Error(`Could not load analysis (HTTP ${response.status})`);
  return response.json() as Promise<T>;
}

const repoColors: Record<string, string> = { artemis: "iris", spring: "mint", angular: "coral" };
const initialRepo = new URLSearchParams(location.search).get("repo");
const endpoint = (id: string) => `/api/repositories/${id}/ranking-input`;

function Workspace() {
  const [repositories, setRepositories] = useState<RepoSpec[]>();
  const [current, setCurrent] = useState(initialRepo ?? "");
  const [ranking, setRanking] = useState<RankingInput>();
  const [error, setError] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    request<RepoSpec[]>("/api/repositories", controller.signal).then((repos) => {
      setRepositories(repos);
      setCurrent((id) => repos.some((repo) => repo.id === id) ? id : repos[0]?.id ?? "");
    }).catch((error: Error) => { if (!controller.signal.aborted) setError(error.message); });
    return () => controller.abort();
  }, [attempt]);

  useEffect(() => {
    if (!current || !repositories?.some((repo) => repo.id === current)) return;
    const controller = new AbortController();
    request<RankingInput>(endpoint(current), controller.signal).then((packet) => {
      if (packet.schemaVersion !== 1 || packet.reportId !== current) throw new Error("Unsupported schema or repository ID.");
      if (!controller.signal.aborted) setRanking(packet);
    }).catch((error: Error) => { if (!controller.signal.aborted) setError(error.message); });
    return () => controller.abort();
  }, [current, repositories, attempt]);

  function select(id: string) {
    if (id === current) return;
    setError("");
    setCurrent(id);
    const url = new URL(location.href);
    url.searchParams.set("repo", id);
    url.hash = "";
    window.scrollTo(0, 0);
    history.replaceState(null, "", url);
  }

  const active = ranking?.reportId === current ? ranking : undefined;
  const repo = repositories?.find(({ id }) => id === current);
  return <div className="shell">
    <aside className="sidebar">
      <div className="brand"><span className="brand-mark"><Blocks size={22} strokeWidth={2.25} /></span><div><strong>CodeAtlas</strong><small>Architecture review</small></div></div>
      <div className="repo-nav">
        <p className="sidebar-label">Repositories</p>
        <nav aria-label="Repositories">
          {repositories?.map((repo) => <button key={repo.id} aria-current={current === repo.id ? "page" : undefined}
            className={current === repo.id ? "selected-repo" : ""} onClick={() => select(repo.id)}>
            <span className={`repo-icon ${repoColors[repo.id] ?? "iris"}`}>{repo.name.slice(0, 1)}</span>
            <span className="repo-label"><strong>{repo.name}</strong><small>{repo.repo.split("/")[0]}</small></span>
            {current === repo.id && <span className="active-dot" aria-hidden="true" />}
          </button>)}
        </nav>
      </div>
      <div className="sidebar-foot"><div className="pipeline-mark"><ScanLine size={16} /></div><div><strong>Static analysis</strong><small>Powered by ast-grep</small></div></div>
    </aside>
    <div className="workspace">
      <header className="topbar"><div><GitFork size={17} /><span>Repositories</span><span className="breadcrumb-slash">/</span><strong>{repo?.name ?? "Workspace"}</strong></div>
        {active && <Badge className="topbar-status"><Activity size={13} />Analysis ready</Badge>}
      </header>
      <main>
        {error ? <Card className="empty" role="alert"><h1>Analysis unavailable</h1><p>{error}</p><Button onClick={() => { setError(""); setAttempt(attempt + 1); }}>Retry</Button></Card>
          : active && repo ? <>
            <section className="hero">
              <div className="hero-title">
                <span className={`repo-icon hero-icon ${repoColors[repo.id] ?? "iris"}`}><Code2 size={25} /></span>
                <div><h1>{repo.name}</h1><div className="hero-meta">
                  <a href={`https://github.com/${repo.repo}`} target="_blank" rel="noreferrer"><GitFork size={15} />{repo.repo}</a>
                </div></div>
              </div>
              <Button variant="outline" asChild><a href={endpoint(repo.id)} download={`${repo.id}-ranking-input.json`}><Download /> Export ranking JSON</a></Button>
            </section>
            <RankingCandidates key={`${current}:${active.currentCommit}`} input={active} />
          </> : <Card className="empty" role="status">{repositories?.length === 0 ? "No analysis available. Run bun run refresh to generate it." : "Loading repository analysis…"}</Card>}
      </main>
    </div>
  </div>;
}

createRoot(document.getElementById("root")!).render(<Workspace />);
