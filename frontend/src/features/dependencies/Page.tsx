/** Dependencies (FE-17): all packages of the analysed commit, the outdated ones and the mean major-version lag. */
import { useAnalysisCtx } from "../../app/analysis-context";
import type { Schemas } from "../../lib/api";
import { formatNumber, formatPercent } from "../../lib/format";
import { useView } from "../../lib/queries";
import { Badge, Card, CardHeader, DataTable, EmptyState, ErrorState, LoadingState, PageHeader, type Column } from "../../ui";

type Deps = Schemas["DependenciesView"];
type Pkg = Deps["packages"][number];
type Outdated = Schemas["OutdatedDependency"];

const PACKAGE_COLUMNS: Column<Pkg>[] = [
  { key: "name", header: "Package", render: (p) => <span className="font-mono text-small">{p.name}</span>, sortValue: (p) => p.name },
  { key: "version", header: "Version", render: (p) => <span className="font-mono text-small">{p.version ?? "–"}</span> },
  { key: "ecosystem", header: "Ecosystem", render: (p) => p.ecosystem, sortValue: (p) => p.ecosystem },
  { key: "direct", header: "Type", render: (p) => (p.direct === null || p.direct === undefined ? "–" : p.direct ? "direct" : "transitive"), sortValue: (p) => (p.direct ? 0 : 1) },
  { key: "scope", header: "Scope", render: (p) => p.scope ?? "–", sortValue: (p) => p.scope ?? "" },
  { key: "licenses", header: "Licenses", render: (p) => (p.licenses.length ? p.licenses.join(", ") : "–") },
  { key: "manifest", header: "Declared in", render: (p) => <span className="font-mono text-caption text-fg-secondary">{p.manifestPath ?? "–"}</span> },
];

const OUTDATED_COLUMNS: Column<Outdated>[] = [
  { key: "name", header: "Package", render: (d) => <span className="font-mono text-small">{d.name}</span>, sortValue: (d) => d.name },
  { key: "lag", header: "Major versions behind", align: "right", render: (d) => <Badge tone={d.majorLag >= 3 ? "danger" : "warning"}>{d.majorLag}</Badge>, sortValue: (d) => d.majorLag },
  { key: "manifest", header: "Declared in", render: (d) => <span className="font-mono text-caption text-fg-secondary">{d.manifestPath ? `${d.manifestPath}${d.manifestLine ? `:${d.manifestLine}` : ""}` : "–"}</span> },
];

export default function DependenciesPage() {
  const ctx = useAnalysisCtx();
  const { data, isLoading, error, refetch } = useView<Deps>(ctx.analysisId, "view.dependencies", { retry: false });
  if (isLoading) return <LoadingState rows={4} />;
  if (error || !data) return <ErrorState error={error} onRetry={() => void refetch()} />;
  const direct = data.packages.filter((p) => p.direct).length;
  return (
    <div className="space-y-4">
      <PageHeader title="Dependencies" subtitle={`${formatNumber(data.packages.length)} packages · ${formatNumber(direct)} direct`} />
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <Kpi label="Packages" value={formatNumber(data.packages.length)} />
        <Kpi label="Outdated (direct)" value={data.outdatedShare === null || data.outdatedShare === undefined ? "–" : formatPercent(data.outdatedShare)} hint="Share of checked direct dependencies behind the latest major version" />
        <Kpi label="Mean major lag" value={data.meanMajorLag === null || data.meanMajorLag === undefined ? "–" : formatNumber(data.meanMajorLag, 2)} hint="Average number of major versions behind the latest release" />
      </div>
      <Card>
        <CardHeader title="Outdated dependencies" subtitle="Direct dependencies at least two major versions behind (or deprecated)" />
        {data.outdated?.length ? (
          <DataTable rows={[...data.outdated]} columns={OUTDATED_COLUMNS} rowKey={(d) => d.entityId} caption="Outdated dependencies" defaultSort={{ key: "lag", dir: "desc" }} maxHeight={360} />
        ) : (
          <EmptyState title={data.outdatedShare === null || data.outdatedShare === undefined ? "Version check not available for this analysis" : "No significantly outdated dependency"} />
        )}
      </Card>
      <Card>
        <CardHeader title="All dependencies" />
        {data.packages.length ? (
          <DataTable rows={[...data.packages]} columns={PACKAGE_COLUMNS} rowKey={(p) => `${p.ecosystem}:${p.name}:${p.version ?? ""}:${p.manifestPath ?? ""}`} caption="Dependencies" defaultSort={{ key: "name", dir: "asc" }} />
        ) : (
          <EmptyState title="No dependencies found" />
        )}
      </Card>
    </div>
  );
}

function Kpi({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <Card title={hint}>
      <p className="text-overline uppercase text-fg-secondary">{label}</p>
      <p className="mt-1 text-kpi tabular-nums text-fg">{value}</p>
    </Card>
  );
}
