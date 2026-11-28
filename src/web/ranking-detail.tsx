import { useRef, useState, type Ref } from "react";
import { ChevronDown, ExternalLink, FileCode2 } from "lucide-react";
import type { RankingInput } from "../server/ranking-input";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { dateFormat, format, percent } from "./format";

export type RankingCandidate = RankingInput["candidates"][number];
type Evidence = RankingInput["evidence"][string];
type Fact = [label: string, value: string | number | null];
type History = { headers: string[]; rows: { commit: string; values: (number | string | null)[] }[] };

const fraction = (value: number | null) => value === null ? null : percent(value);
const display = (value: Fact[1]) => value === null ? "—" : typeof value === "number" ? format(value) : value;

const importKinds: Record<Evidence["kind"], string> = {
  import: "Import", reExport: "Re-export", typeOnly: "Type-only import", dynamicImport: "Dynamic import",
  require: "Require", staticMember: "Static member import",
};
const methods: Record<Evidence["resolution"], string> = {
  jvmSymbol: "JVM symbol", pythonModule: "Python module", relativeScript: "Relative path",
  workspaceAlias: "Workspace alias", rootTsconfigPath: "Root TypeScript alias",
};

function details(candidate: RankingCandidate, commit: string): { facts: Fact[]; history: History } {
  if (candidate.kind === "cycle") {
    const { metrics, testedCut } = candidate;
    return {
      facts: [
        ["Internal boundaries", metrics.directedBoundaries], ["Import sites", metrics.importSites],
        ["Edge density", fraction(metrics.edgeDensity)], ["Modules in product-source cycles", metrics.productCyclicMembers],
        ["Outside importing modules", metrics.outsideImportingModules], ["Cyclic modules after tested cut", testedCut.cyclicMembersAfterRemoval],
      ],
      history: { headers: ["Cycle members", "Internal sites", "Member overlap"], rows: [
        ...candidate.history.map(({ commit, overlap }) => ({
          commit, values: [overlap?.members ?? null, overlap?.importSites ?? null, fraction(overlap?.jaccard ?? null)],
        })),
        { commit, values: [metrics.members, metrics.importSites, fraction(1)] },
      ] },
    };
  }
  if (candidate.kind === "moduleCoupling") {
    const { incoming, outgoing, inventory } = candidate.metrics;
    return {
      facts: [
        ["Incoming modules", incoming.modules], ["Outgoing modules", outgoing.modules],
        ["Transitive consumers", incoming.transitiveModules], ["Transitive dependencies", outgoing.transitiveModules],
        ["Product-source consumers", incoming.productModules], ["Files imported from this module", fraction(incoming.shareOfOwnFilesImported)],
      ],
      history: { headers: ["Incoming modules", "Outgoing modules", "Incoming sites", "Source lines"], rows: [
        ...candidate.history.map(({ commit, observation }) => ({
          commit, values: [observation?.incomingModules ?? null, observation?.outgoingModules ?? null,
            observation?.incomingSites ?? null, observation?.sourceLines ?? null],
        })),
        { commit, values: [incoming.modules, outgoing.modules, incoming.sites, inventory.roles.source?.lines ?? 0] },
      ] },
    };
  }
  const { boundary, metrics } = candidate;
  return {
    facts: [
      ["Import sites", boundary.sites], ["Product-source sites", boundary.productNonTypeSites], ["Importing files", boundary.consumerFiles],
      ["Imported files", boundary.targetFiles], ["Sites per 1,000 importer lines", metrics.sitesPerKlocOfImporter],
      ["Share of importer’s outgoing sites", fraction(metrics.shareOfImporterOutgoingSites)],
    ],
    history: { headers: ["Import sites", "Importing files", "Sites per 1,000 lines", "Share of outgoing sites"], rows: [
      ...candidate.history.map((row) => ({ commit: row.commit, values: [row.sites, row.consumerFiles,
        row.sitesPerKlocOfImporter, fraction(row.shareOfImporterOutgoingSites)] })),
      { commit, values: [boundary.sites, boundary.consumerFiles, metrics.sitesPerKlocOfImporter, fraction(metrics.shareOfImporterOutgoingSites)] },
    ] },
  };
}

export function CandidateDetail({ candidate, input, label, headingRef }: {
  candidate: RankingCandidate; input: RankingInput; label: string; headingRef: Ref<HTMLHeadingElement>;
}) {
  const refs = candidate.evidenceIds.filter((id) => input.evidence[id]);
  const [evidenceId, setEvidenceId] = useState(refs[0]);
  const source = useRef<HTMLHeadingElement>(null);
  const ref = evidenceId ? input.evidence[evidenceId] : undefined;
  const { facts, history } = details(candidate, input.currentCommit);

  function openEvidence(id: string) {
    setEvidenceId(id);
    requestAnimationFrame(() => source.current?.focus());
  }

  return <Card className="ranking-detail" aria-labelledby="candidate-title">
    <div className="ranking-detail-heading">
      <span>{label}</span>
      <h3 id="candidate-title" ref={headingRef} tabIndex={-1}>{candidate.title}</h3>
    </div>
    <dl className="ranking-facts">{facts.map(([label, value]) => <div key={label}><dt>{label}</dt><dd>{display(value)}</dd></div>)}</dl>
    {candidate.kind === "cycle" && <section className="ranking-detail-section">
      <h4>Cycle path</h4>
      <ol className="ranking-path">{candidate.witness.map(({ from, to, evidenceId }) => <li key={evidenceId}>
        <button onClick={() => openEvidence(evidenceId)} title={`View source for ${from} → ${to}`}>{from} → {to}</button>
      </li>)}</ol>
      {candidate.productWitness && <details className="ranking-subsection">
        <summary>Product-source cycle path <ChevronDown size={15} className="disclosure-chevron" /></summary>
        <ol className="ranking-path">{candidate.productWitness.map(({ from, to, evidenceId }) => <li key={evidenceId}>
          <button onClick={() => openEvidence(evidenceId)} title={`View source for ${from} → ${to}`}>{from} → {to}</button>
        </li>)}</ol>
      </details>}
      <p className="ranking-note">The tested cut removes {format(candidate.testedCut.boundary.sites)} {candidate.testedCut.boundary.sites === 1 ? "import site" : "import sites"} on <strong>{candidate.testedCut.boundary.from} → {candidate.testedCut.boundary.to}</strong> in the graph simulation.</p>
      <details className="ranking-subsection"><summary>Member modules <ChevronDown size={15} className="disclosure-chevron" /></summary>
        <ul className="ranking-members">{candidate.members.map((module) => <li key={module}>{module}</li>)}</ul>
      </details>
    </section>}
    {candidate.kind === "moduleCoupling" && candidate.hotspots.length > 0 && <section className="ranking-detail-section">
      <h4>Most widely imported files</h4>
      <ul className="ranking-hotspots">{candidate.hotspots.map((file) => <li key={file.path}>
        <button onClick={() => openEvidence(file.evidenceIds[0]!)} disabled={!file.evidenceIds.length} title={file.path}>
          <strong>{file.path.split("/").at(-1)}</strong><small>{file.path}</small>
        </button>
        <span>{format(file.incomingModules)} importing {file.incomingModules === 1 ? "module" : "modules"}</span>
      </li>)}</ul>
    </section>}
    {history.rows.length > 1 && <section className="ranking-detail-section"><h4>Revision history</h4>
      <div className="ranking-table" tabIndex={0} role="region" aria-label="Candidate measurements by revision"><table>
        <thead><tr><th scope="col">Revision</th>{history.headers.map((header) => <th scope="col" key={header}>{header}</th>)}</tr></thead>
        <tbody>{history.rows.toReversed().map(({ commit, values }) => {
          const date = input.snapshots.find((snapshot) => snapshot.commit === commit)?.date;
          return <tr key={commit}><th scope="row"><a href={`https://github.com/${input.repository}/commit/${commit}`} target="_blank" rel="noreferrer" title={commit}>
            {date ? <time dateTime={date}>{dateFormat.format(new Date(date))}</time> : commit.slice(0, 7)}
          </a></th>{values.map((value, index) => <td key={history.headers[index]}>{display(value)}</td>)}</tr>;
        })}</tbody>
      </table></div>
    </section>}
    {ref && <section className="ranking-detail-section ranking-source">
      <div className="ranking-source-title"><div><FileCode2 size={17} /><h4 ref={source} tabIndex={-1}>Source evidence</h4></div>
        <Button size="sm" variant="outline" asChild><a href={ref.url} target="_blank" rel="noreferrer">Open on GitHub <ExternalLink /></a></Button>
      </div>
      {refs.length > 1 && <label className="ranking-source-select">Citation <select value={evidenceId} onChange={(event) => setEvidenceId(event.target.value)}>
        {refs.map((id, index) => {
          const { path, line } = input.evidence[id]!;
          return <option key={id} value={id}>{index + 1}. {path.split("/").at(-1)} · L{line}</option>;
        })}
      </select></label>}
      <figure className="ranking-code">
        <figcaption title={ref.path}>{ref.path}</figcaption>
        <pre aria-label="Source excerpt">{ref.excerpt.split("\n").map((line, index) =>
          <code key={index}><span aria-hidden="true">{ref.line + index}</span>{line || " "}</code>)}</pre>
      </figure>
      <p className="ranking-note">{importKinds[ref.kind]} · {methods[ref.resolution]} · {ref.sourceRole} → {ref.targetRole}
        {ref.parseErrorAtEitherEnd && " · Parser error flagged"}{ref.excerptTruncated && " · Excerpt shortened"}</p>
      <p className="ranking-target"><a href={ref.targetUrl} target="_blank" rel="noreferrer">Target source file <ExternalLink size={13} /></a></p>
    </section>}
  </Card>;
}
