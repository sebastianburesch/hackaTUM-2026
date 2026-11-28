import { useMemo, useRef, useState } from "react";
import { ChevronDown, ChevronLeft, ChevronRight, GitCommitHorizontal, GitCompare, ListChecks, Network, Search, TrendingUp } from "lucide-react";
import type { RankingInput } from "../server/ranking-input";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { CandidateDetail, type RankingCandidate } from "./ranking-detail";
import { dateFormat, format } from "./format";

const categories = {
  cycle: { label: "Cycles", singular: "Cycle", Icon: GitCompare, color: "rose" },
  moduleCoupling: { label: "Module coupling", singular: "Module coupling", Icon: Network, color: "purple" },
  boundaryGrowth: { label: "Growing boundaries", singular: "Growing boundary", Icon: TrendingUp, color: "teal" },
} as const;

type Category = keyof typeof categories;
const categoryOrder = Object.keys(categories) as Category[];
const pageSize = 10;

function importSites(candidate: RankingCandidate) {
  if (candidate.kind === "cycle") return candidate.metrics.importSites;
  if (candidate.kind === "boundaryGrowth") return candidate.boundary.sites;
  return candidate.metrics.incoming.sites + candidate.metrics.outgoing.sites;
}

function rowSummary(candidate: RankingCandidate) {
  if (candidate.kind === "cycle") return `${format(candidate.members.length)} modules · ${format(candidate.metrics.productCyclicMembers)} in product-source cycles`;
  if (candidate.kind === "moduleCoupling") return `${format(candidate.metrics.incoming.modules)} incoming · ${format(candidate.metrics.outgoing.modules)} outgoing modules`;
  return `${format(candidate.boundary.sites)} import sites · ${format(candidate.boundary.consumerFiles)} importing files`;
}

export function RankingCandidates({ input }: { input: RankingInput }) {
  const [filter, setFilter] = useState<Category | "all">("all");
  const [query, setQuery] = useState("");
  const [order, setOrder] = useState("category");
  const [page, setPage] = useState(0);
  const [selectedId, setSelectedId] = useState("");
  const detail = useRef<HTMLHeadingElement>(null);
  const indexed = useMemo(() => input.candidates.map((candidate) => {
    const locations = candidate.evidenceIds.flatMap((id) => {
      const ref = input.evidence[id];
      return ref ? [ref.path, ref.target, ref.specifier] : [];
    });
    const modules = candidate.kind === "cycle" ? candidate.members : [];
    return { candidate, text: [candidate.title, candidate.id, ...modules, ...locations].join(" ").toLowerCase() };
  }), [input]);

  const terms = query.toLowerCase().trim().split(/\s+/).filter(Boolean);
  const results = indexed.filter(({ candidate, text }) => (filter === "all" || filter === candidate.kind)
    && terms.every((term) => text.includes(term))).map(({ candidate }) => candidate)
    .sort((a, b) => (order === "sites" ? importSites(b) - importSites(a)
      : categoryOrder.indexOf(a.kind) - categoryOrder.indexOf(b.kind) || importSites(b) - importSites(a)) || a.id.localeCompare(b.id));
  const pages = Math.ceil(results.length / pageSize);
  const rows = results.slice(page * pageSize, (page + 1) * pageSize);
  const selected = rows.find(({ id }) => id === selectedId) ?? rows[0];
  const current = input.snapshots.find(({ commit }) => commit === input.currentCommit);

  function select(id: string) {
    setSelectedId(id);
    if (matchMedia("(max-width: 900px)").matches) requestAnimationFrame(() => detail.current?.focus());
  }

  return <section aria-labelledby="ranking-title" className="ranking-page">
    <Card className="ranking-overview">
      <div className="ranking-heading">
        <div className="panel-icon purple"><ListChecks size={20} /></div>
        <div><h2 id="ranking-title">Ranking candidates</h2><p>Measured dependencies and source evidence for LLM review.</p></div>
        <a className="commit" href={`https://github.com/${input.repository}/commit/${input.currentCommit}`} target="_blank" rel="noreferrer" title={input.currentCommit}>
          <GitCommitHorizontal size={15} />{input.currentCommit.slice(0, 7)}
        </a>
      </div>
      {current && <RankingCoverage input={input} current={current} />}
    </Card>
    <div className="ranking-workspace">
      <Card className="ranking-list">
        <div className="ranking-controls">
          <div role="group" aria-label="Filter by candidate type" className="ranking-filters">
            <button aria-pressed={filter === "all"} onClick={() => { setFilter("all"); setPage(0); }}>All <span>{input.candidateCounts.total}</span></button>
            {categoryOrder.map((kind) => <button key={kind} aria-pressed={filter === kind} onClick={() => { setFilter(kind); setPage(0); }}>
              {categories[kind].label} <span>{input.candidateCounts[kind]}</span>
            </button>)}
          </div>
          <label className="ranking-search"><Search size={16} aria-hidden="true" />
            <Input type="search" aria-label="Search modules and source files" placeholder="Search modules or files" value={query}
              onChange={(event) => { setQuery(event.target.value); setPage(0); }} />
          </label>
          <div className="ranking-list-meta">
            <p aria-live="polite">{format(results.length)} {results.length === 1 ? "candidate" : "candidates"}</p>
            <label>Sort <select value={order} onChange={(event) => { setOrder(event.target.value); setPage(0); }}>
              <option value="category">By category</option><option value="sites">Most import sites</option>
            </select></label>
          </div>
        </div>
        {rows.length > 0 ? <ul className="ranking-rows">{rows.map((candidate) => {
          const { Icon, color, singular } = categories[candidate.kind];
          return <li key={candidate.id}><button aria-pressed={selected?.id === candidate.id} onClick={() => select(candidate.id)}>
            <span className={`panel-icon ${color}`} title={singular}><Icon size={16} aria-hidden="true" /></span>
            <span><strong>{candidate.title}</strong><small>{rowSummary(candidate)}</small></span><ChevronRight size={15} aria-hidden="true" />
          </button></li>;
        })}</ul> : <p className="ranking-empty">{input.candidates.length ? "No candidates match these filters." : "No candidates qualified for this revision."}</p>}
        {pages > 1 && <nav className="ranking-pagination" aria-label="Candidate pages">
          <Button size="icon" variant="outline" aria-label="Previous page" disabled={page === 0} onClick={() => setPage(page - 1)}><ChevronLeft /></Button>
          <span>Page {page + 1} of {pages}</span>
          <Button size="icon" variant="outline" aria-label="Next page" disabled={page + 1 >= pages} onClick={() => setPage(page + 1)}><ChevronRight /></Button>
        </nav>}
      </Card>
      {selected && <CandidateDetail key={selected.id} candidate={selected} input={input} label={categories[selected.kind].singular} headingRef={detail} />}
    </div>
  </section>;
}

function RankingCoverage({ input, current }: { input: RankingInput; current: RankingInput["snapshots"][number] }) {
  const { coverage, graph } = current;
  return <>
    <dl className="ranking-overview-stats">
      {([
        ["Candidates", input.candidateCounts.total],
        ["Measured boundaries", graph.boundaries],
        ["Product-source boundaries", graph.productBoundaries],
        ["Sampled revisions", input.snapshots.length],
      ] as const).map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{format(value)}</dd></div>)}
    </dl>
    <details className="ranking-coverage">
      <summary>Revision history and coverage <ChevronDown size={16} className="disclosure-chevron" /></summary>
      <p>The product-source graph keeps source-to-source imports and filters type-only references. Source roles follow file paths.</p>
      <div className="ranking-table" tabIndex={0} role="region" aria-label="Coverage by revision"><table>
        <thead><tr><th>Revision</th><th>Source lines</th><th>Boundaries</th><th>Product-source boundaries</th>
          <th>Files analyzed</th><th>Files with parser errors</th><th>Skipped files</th><th>Unresolved local imports</th></tr></thead>
        <tbody>{input.snapshots.toReversed().map(({ commit, date, coverage, graph }) => <tr key={commit}>
          <th scope="row"><a href={`https://github.com/${input.repository}/commit/${commit}`} target="_blank" rel="noreferrer" title={commit}>
            {date ? <time dateTime={date}>{dateFormat.format(new Date(date))}</time> : commit.slice(0, 7)}
          </a></th>
          <td>{format(coverage.lines)}</td><td>{format(graph.boundaries)}</td><td>{format(graph.productBoundaries)}</td>
          <td>{format(coverage.files)}</td><td>{format(coverage.parseErrorFiles)}</td>
          <td>{format(coverage.skipped.binary + coverage.skipped.oversized)}</td><td>{format(coverage.outcomes.unresolvedLocal ?? 0)}</td>
        </tr>)}</tbody>
      </table></div>
    </details>
  </>;
}
