/** Shared UI kit (Abschnitt 17.4). Owned by the backbone; extensions via CCR. Features import from here. */
export { ChartFrame, chartPalette, Sparkline } from "./charts";
export { CodeExcerpt, PermalinkButton } from "./code";
export { DrawerShell } from "./drawer";
export { FactRow, FindingCard } from "./findings";
export { GlossaryTerm, MetricCatalogContext, WhyPopover, type MetricDef } from "./popovers";
export { Badge, Button, Card, CardHeader, Overline, SegmentedControl, Skeleton, Toggle } from "./primitives";
export { RepoFilter } from "./repo-filter";
export {
  CandidateBadge,
  CoverageChip,
  DimensionTile,
  EffortChip,
  GradeBadge,
  ImpactChip,
  ProvenanceBadge,
  SeverityIcon,
  TrendIndicator,
} from "./scores";
export { EmptyState, ErrorState, FeaturePlaceholder, LoadingState, PageHeader } from "./states";
export { DataTable, type Column } from "./table";
