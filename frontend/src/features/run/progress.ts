/** Folds the SSE progress events and the persisted stage counts into a stepper model (FE-01, pure). */
import type { ProgressEvent } from "../../lib/events";

export type StepState = "running" | "succeeded" | "cached" | "stubbed" | "skipped" | "not_applicable" | "failed";
export type StageState = "pending" | "running" | "done" | "failed";

export interface StepRow {
  step: string;
  stage: number;
  module: string;
  state: StepState;
  durationMs: number | null;
}

export interface RunModel {
  stages: { stage: number; state: StageState; counts: Record<string, number> }[];
  steps: StepRow[];
  snapshot: { index: number; total: number } | null;
  /** True while the runner replays the historic snapshots (phase B), before the HEAD stages run. */
  historyActive: boolean;
  /** Share of cached step runs over historic snapshots (blob/step cache, Phase B). */
  cacheHitRate: number | null;
  partialStage: number;
}

const DONE = new Set(["succeeded", "cached", "stubbed", "skipped", "not_applicable"]);

/** Step events of historic snapshots carry their snapshot sha (or `head: false`); only HEAD events drive the stepper. */
function isHead(data: Record<string, unknown>, headSha: string | null | undefined): boolean {
  if (data.head === false) return false;
  if (data.head === true) return true;
  if (typeof data.snapshot === "string" && headSha) return data.snapshot === headSha;
  return true;
}

export function buildRunModel(
  events: ProgressEvent[],
  stageCounts: { stage: number; counts: Record<string, number> }[],
  analysisStatus: string | undefined,
  headSha?: string | null,
): RunModel {
  const steps = new Map<string, StepRow>();
  const finishedStages = new Set<number>();
  let snapshot: RunModel["snapshot"] = null;
  let historic = 0;
  let historicCached = 0;
  let partialStage = 0;
  let phase: string | null = null;
  const historic_shas = new Set<string>();
  let headAfterHistory = false;

  for (const { event, data } of events) {
    const head = isHead(data, headSha);
    if (event === "phase_started") phase = String(data.phase ?? "");
    // The runner numbers snapshots from 1.
    if (event === "snapshot_started") snapshot = { index: Math.max(1, Number(data.index ?? 1)), total: Number(data.total ?? 0) };
    if (event.startsWith("step_") && !head && typeof data.snapshot === "string") {
      historic_shas.add(data.snapshot);
      headAfterHistory = false;
    }
    if (event.startsWith("step_") && head && historic_shas.size > 0) headAfterHistory = true;
    if (event === "stage_finished") finishedStages.add(Number(data.stage));
    if (event === "partial_ready") partialStage = Math.max(partialStage, Number(data.stage ?? 0));
    if (event === "step_finished" && !head) {
      historic += 1;
      if (data.status === "cached") historicCached += 1;
    }
    if ((event === "step_started" || event === "step_finished") && head) {
      const id = String(data.step ?? "");
      steps.set(id, {
        step: id,
        stage: Number(data.stage ?? 0),
        module: String(data.module ?? ""),
        state: event === "step_started" ? "running" : (String(data.status ?? "succeeded") as StepState),
        durationMs: event === "step_finished" ? Number(data.duration_ms ?? data.durationMs ?? 0) : null,
      });
    }
  }

  const finished = analysisStatus === "succeeded";
  const historyActive = !finished && phase !== "C" && (phase === "B" || (historic_shas.size > 0 && !headAfterHistory));
  if (!snapshot && historic_shas.size > 0) snapshot = { index: historic_shas.size, total: 0 };
  const raw = [1, 2, 3, 4, 5, 6, 7].map((stage) => {
    const persisted = stageCounts.find((s) => s.stage === stage)?.counts ?? {};
    const live = [...steps.values()].filter((s) => s.stage === stage);
    const counts: Record<string, number> = { ...persisted };
    // Persisted counts sum up every snapshot run; prefer the HEAD steps seen live.
    if (steps.size > 0) {
      for (const k of Object.keys(counts)) delete counts[k];
      for (const s of live) counts[s.state] = (counts[s.state] ?? 0) + 1;
    }
    const started = live.length > 0 || Object.values(counts).some((n) => n > 0);
    const running = live.some((s) => !DONE.has(s.state) && s.state !== "failed");
    return { stage, counts, started, running, failed: (counts.failed ?? 0) > 0 };
  });
  const lastStarted = Math.max(0, ...raw.filter((s) => s.started).map((s) => s.stage));
  const stages = raw.map(({ stage, counts, started, running, failed }) => {
    let state: StageState = "pending";
    if (finished || finishedStages.has(stage) || (started && stage < lastStarted)) state = "done";
    else if ((started || running) && !historyActive) state = "running";
    if (failed && analysisStatus === "failed") state = "failed";
    return { stage, state, counts };
  });

  return {
    stages,
    steps: [...steps.values()].sort((a, b) => a.stage - b.stage || a.step.localeCompare(b.step)),
    snapshot,
    historyActive,
    cacheHitRate: historic ? historicCached / historic : null,
    partialStage,
  };
}
