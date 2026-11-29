/** Shared UI kit (Abschnitt 17.4). Owned by the backbone; extensions via CCR. Features import from here. */
export { Sparkline, TimeSeriesChart, type TimeSeries } from "./charts";
export { CodeDrawer, type CodeTarget, type RepoLocation } from "./code-viewer";
export { CodeExcerpt, PermalinkButton } from "./code";
export { DrawerShell } from "./drawer";
export { FactRow, FindingCard } from "./findings";
export { MetricCatalogContext, WhyPopover, type MetricDef } from "./popovers";
export { Badge, Button, Card, CardHeader, SegmentedControl, Skeleton, Toggle } from "./primitives";
export { RepoFilter } from "./repo-filter";
export {
  CandidateBadge,
  displayScore,
  EffortChip,
  ImpactChip,
  ProvenanceBadge,
  ScoreBadge,
  scoreTone,
  SeverityIcon,
  TrendIndicator,
} from "./scores";
export { EmptyState, ErrorState, FeaturePlaceholder, LiveDot, LoadingState, PageHeader, Spinner } from "./states";
export { DataTable, type Column } from "./table";
export * as ui from "./shadcn";
