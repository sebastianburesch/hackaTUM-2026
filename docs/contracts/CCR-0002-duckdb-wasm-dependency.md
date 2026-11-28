# CCR-0002 – Frontend dependency `@duckdb/duckdb-wasm`

**Requested by:** fe-16 · **Status:** proposed (applied on `mod/fe-16`, please confirm) · **Date:** 2026-11-28

## Motivation
FE-16 (SQL-Konsole) is specified as duckdb-wasm in the browser over `metrics.parquet` (Abschnitt 29, Anhang A: no
server-side SQL). The package is not part of the backbone's `frontend/package.json`.

## Exact change
```diff
 // frontend/package.json – dependencies
+    "@duckdb/duckdb-wasm": "1.32.0",
```
plus the corresponding `package-lock.json` entries (additions only: duckdb-wasm, apache-arrow and its helpers).
1.32.0 is the newest non-dev release (`latest` on npm is a dev build).

## Affected modules
FE-16 only. The engine is loaded lazily (`features/sql/engine.ts`, dynamic import), so the initial bundle is
unchanged; the build emits the WASM files (~34–39 MB, ~8 MB gzip) as separate assets that are fetched only when
the SQL console loads data. nginx must serve `.wasm` as `application/wasm` (default `mime.types` does).

## Migration
`npm ci` picks it up; no API or contract change.
