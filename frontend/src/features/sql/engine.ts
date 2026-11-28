/**
 * DuckDB-WASM engine (FE-16) [POC: DuckDB] – loaded lazily on first use, runs entirely in the browser.
 * `metrics.parquet` of the analysis is registered as view `metrics` (optionally a second analysis as `metrics_b`).
 * No server-side SQL (Anhang A).
 */
import * as duckdb from "@duckdb/duckdb-wasm";
import ehWorker from "@duckdb/duckdb-wasm/dist/duckdb-browser-eh.worker.js?url";
import mvpWorker from "@duckdb/duckdb-wasm/dist/duckdb-browser-mvp.worker.js?url";
import ehWasm from "@duckdb/duckdb-wasm/dist/duckdb-eh.wasm?url";
import mvpWasm from "@duckdb/duckdb-wasm/dist/duckdb-mvp.wasm?url";

import { API_BASE } from "../../lib/api";

export interface QueryResult {
  columns: string[];
  rows: Record<string, unknown>[];
  ms: number;
}

let instance: Promise<duckdb.AsyncDuckDB> | null = null;

function database(): Promise<duckdb.AsyncDuckDB> {
  instance ??= (async () => {
    const bundle = await duckdb.selectBundle({ mvp: { mainModule: mvpWasm, mainWorker: mvpWorker }, eh: { mainModule: ehWasm, mainWorker: ehWorker } });
    const worker = new Worker(bundle.mainWorker ?? mvpWorker);
    const db = new duckdb.AsyncDuckDB(new duckdb.VoidLogger(), worker);
    await db.instantiate(bundle.mainModule, bundle.pthreadWorker);
    return db;
  })();
  return instance;
}

/** Register `metrics.parquet` of an analysis under a view name (`metrics`, `metrics_b`). */
export async function loadAnalysis(analysisId: string, view: "metrics" | "metrics_b"): Promise<number> {
  const response = await fetch(`${API_BASE}/analyses/${encodeURIComponent(analysisId)}/artifacts/metrics.parquet`);
  if (!response.ok) throw new Error(`metrics.parquet: HTTP ${response.status}`);
  const bytes = new Uint8Array(await response.arrayBuffer());
  const db = await database();
  const file = `${view}-${analysisId}.parquet`;
  await db.registerFileBuffer(file, bytes);
  const conn = await db.connect();
  try {
    await conn.query(`CREATE OR REPLACE VIEW ${view} AS SELECT * FROM read_parquet('${file}')`);
    const count = await conn.query(`SELECT count(*)::INTEGER AS n FROM ${view}`);
    return Number(count.toArray()[0]?.n ?? 0);
  } finally {
    await conn.close();
  }
}

export async function runQuery(sql: string, limit = 1000): Promise<QueryResult> {
  const db = await database();
  const conn = await db.connect();
  const started = performance.now();
  try {
    const table = await conn.query(sql);
    const columns = table.schema.fields.map((f) => f.name);
    const rows = table
      .toArray()
      .slice(0, limit)
      .map((row) => {
        const plain = row.toJSON() as Record<string, unknown>;
        // BigInt values (COUNT, INTEGER sums) are not JSON/Intl friendly.
        for (const key of Object.keys(plain)) if (typeof plain[key] === "bigint") plain[key] = Number(plain[key]);
        return plain;
      });
    return { columns, rows, ms: Math.round(performance.now() - started) };
  } finally {
    await conn.close();
  }
}
