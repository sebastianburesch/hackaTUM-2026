/**
 * MSW handlers (Abschnitt 17.1): serve the REAL backend responses recorded by
 * `make fixtures-frontend` (backend/scripts/export_frontend_fixtures.py) from `./fixtures`.
 * Two demo projects: `demo-project` (repo analysis `demo-analysis`) and `demo-system-project`
 * (system analysis `demo-system-analysis`). Unknown resources answer with RFC 9457 problem details, exactly
 * like the backend. Features can append handlers in `src/mocks/<feature>.ts` and register them here.
 */
import { http, HttpResponse, type JsonBodyType } from "msw";

type Json = JsonBodyType;

const files = import.meta.glob<Json>("./fixtures/**/*.json", { eager: true, import: "default" });

function fixture(name: string): Json | undefined {
  return files[`./fixtures/${name.replace(/:/g, "%3A")}.json`];
}

const API = "/api/v1";

const PROJECT_PREFIX: Record<string, string> = { "demo-project": "", "demo-system-project": "system." };
const ANALYSIS_PREFIX: Record<string, string> = { "demo-analysis": "", "demo-system-analysis": "system." };

function problem(status: number, title: string, detail?: string) {
  return HttpResponse.json({ type: "about:blank", title, status, detail }, { status, headers: { "Content-Type": "application/problem+json" } });
}

function serve(name: string | undefined) {
  const body = name === undefined ? undefined : fixture(name);
  return body === undefined ? problem(404, "Not Found", "no recorded fixture") : HttpResponse.json(body);
}

function analysisFixture(aid: string, name: string) {
  const prefix = ANALYSIS_PREFIX[aid];
  return serve(prefix === undefined ? undefined : `${prefix}${name}`);
}

/** Filter the recorded finding page like the backend does (dimension, severity, rule, repo, q). */
function filterFindings(aid: string, url: URL) {
  const prefix = ANALYSIS_PREFIX[aid];
  const page = prefix === undefined ? undefined : (fixture(`${prefix}findings`) as { items: Record<string, unknown>[]; ranks: number[] } | undefined);
  if (!page) return problem(404, "Not Found");
  const get = (k: string) => url.searchParams.get(k);
  const q = get("q")?.toLowerCase();
  const keep = page.items
    .map((item, index) => ({ item, rank: page.ranks[index] ?? index + 1 }))
    .filter(({ item }) => !get("dimension") || item.dimension === get("dimension"))
    .filter(({ item }) => !get("severity") || item.severity === get("severity"))
    .filter(({ item }) => !get("rule") || item.ruleId === get("rule"))
    .filter(({ item }) => !get("repo") || (item.repoKeys as string[] | undefined)?.includes(get("repo") ?? ""))
    .filter(({ item }) => !q || `${String(item.title)} ${String(item.summary)}`.toLowerCase().includes(q));
  const limit = Number(get("limit") ?? 50);
  const slice = keep.slice(0, limit);
  return HttpResponse.json({ items: slice.map((x) => x.item), ranks: slice.map((x) => x.rank), total: keep.length, nextCursor: null } as Json);
}

/** SSE replay for the run page: a finished analysis immediately reports `done`. */
function events() {
  const encoder = new TextEncoder();
  const stream = new ReadableStream({
    start(controller) {
      controller.enqueue(encoder.encode(`event: stage_finished\ndata: ${JSON.stringify({ stage: 7, status: "succeeded" })}\n\n`));
      controller.enqueue(encoder.encode(`event: done\ndata: ${JSON.stringify({ status: "succeeded" })}\n\n`));
      controller.close();
    },
  });
  return new HttpResponse(stream, { headers: { "Content-Type": "text/event-stream", "Cache-Control": "no-cache" } });
}

export const handlers = [
  http.get(`${API}/health`, () => serve("health")),
  http.get(`${API}/version`, () => serve("version")),
  http.get(`${API}/projects`, () => serve("projects")),
  http.post(`${API}/projects`, () => HttpResponse.json(fixture("project") ?? {}, { status: 201 })),
  http.get(`${API}/projects/:pid`, ({ params }) => {
    const prefix = PROJECT_PREFIX[String(params.pid)];
    return serve(prefix === undefined ? undefined : `${prefix}project`);
  }),
  http.get(`${API}/projects/:pid/analyses`, ({ params }) => {
    const prefix = PROJECT_PREFIX[String(params.pid)];
    return serve(prefix === undefined ? undefined : `${prefix}analyses`);
  }),
  http.post(`${API}/projects/:pid/analyses`, ({ params }) => {
    const system = params.pid === "demo-system-project";
    return HttpResponse.json(
      {
        jobIds: ["demo-job-1"],
        analysisIds: [system ? "demo-system-part-1" : "demo-analysis"],
        systemJobId: system ? "demo-job-4" : null,
        systemAnalysisId: system ? "demo-system-analysis" : null,
        deduplicated: [],
      },
      { status: 202 },
    );
  }),
  http.get(`${API}/jobs/:jid`, () => serve("job")),
  http.get(`${API}/analyses/:aid`, ({ params }) => analysisFixture(String(params.aid), "analysis")),
  http.get(`${API}/analyses/:aid/events`, () => events()),
  http.get(`${API}/analyses/:aid/overview`, ({ params }) => analysisFixture(String(params.aid), "overview")),
  http.post(`${API}/analyses/:aid/actions`, ({ params }) => analysisFixture(String(params.aid), "actions")),
  http.get(`${API}/analyses/:aid/compare/options`, ({ params }) => (params.aid === "demo-analysis" ? serve("compare-options") : problem(422, "Validation failed"))),
  http.get(`${API}/analyses/:aid/compare`, ({ params }) => (params.aid === "demo-analysis" ? serve("compare") : problem(422, "Validation failed"))),
  http.post(`${API}/analyses/:aid/findings/:fp/action`, ({ params }) =>
    HttpResponse.json({ fingerprint: String(params.fp), title: "Resolve the finding", steps: ["Inspect the reported code.", "Apply the suggested fix."], provenance: "template", model: null }),
  ),
  http.get(`${API}/analyses/:aid/findings`, ({ params, request }) => filterFindings(String(params.aid), new URL(request.url))),
  http.get(`${API}/analyses/:aid/findings/:fp`, ({ params }) => analysisFixture(String(params.aid), `finding/${String(params.fp)}`)),
  http.get(`${API}/analyses/:aid/erosion`, ({ params }) => (params.aid === "demo-analysis" ? serve("erosion") : problem(422, "Validation failed"))),
  http.get(`${API}/analyses/:aid/erosion/:fp`, ({ params }) => (params.aid === "demo-analysis" ? serve(`erosion/${String(params.fp)}`) : problem(422, "Validation failed"))),
  http.get(`${API}/analyses/:aid/findings/:fp/origin`, ({ params }) =>
    params.aid === "demo-analysis" ? serve(`origin/${String(params.fp)}`) : problem(422, "Validation failed", "finding origins are available for repository analyses"),
  ),
  http.get(`${API}/analyses/:aid/views/:key`, ({ params }) => {
    const prefix = ANALYSIS_PREFIX[String(params.aid)];
    return serve(prefix === undefined ? undefined : `${prefix}views/${String(params.key)}`);
  }),
  http.get(`${API}/analyses/:aid/entities/*`, ({ params, request }) => {
    const entity = decodeURIComponent(new URL(request.url).pathname.split("/entities/")[1] ?? "");
    return params.aid === "demo-analysis" && entity === "module:order" ? serve("entity.module-order") : problem(404, "Not Found", `entity ${entity}`);
  }),
  http.get(`${API}/admin/llm-usage`, () => serve("llm-usage")),
];
