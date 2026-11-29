/**
 * API access (Abschnitt 16, 17.1). Server state goes exclusively through TanStack Query (see ./queries.ts).
 * The typed client is generated from the OpenAPI schema (`@reposcope/api-client`); errors are RFC 9457
 * problem details and surface as `ApiError`.
 */
import { createApiClient, type Schemas } from "@reposcope/api-client";

export type { Schemas };
export type AnalysisOut = Schemas["AnalysisOut"];
export type ProjectOut = Schemas["ProjectOut"];
export type FindingOut = Schemas["Finding"];
export type FindingPage = Schemas["FindingPageOut"];
export type FindingDetail = Schemas["FindingDetail"];
export type FindingOrigin = Schemas["FindingOrigin"];
export type OverviewView = Schemas["OverviewView"];
export type DimensionScore = Schemas["DimensionScore"];
export type FindingCardData = Schemas["FindingCardData"];
export type GradeImpact = Schemas["GradeImpact"];
export type Severity = Schemas["Severity"];
export type Grade = Schemas["Grade"];
export type Dimension = Schemas["Dimension"];
export type Effort = Schemas["Effort"];
export type CodeSpan = Schemas["CodeSpan"];
export type Fact = Schemas["Fact"];

export const API_BASE = "/api/v1";

export interface Problem {
  type?: string;
  title: string;
  status: number;
  detail?: string;
  errors?: { field: string | null; message: string }[];
}

export class ApiError extends Error {
  readonly status: number;
  readonly problem: Problem;

  constructor(problem: Problem) {
    super(problem.detail ?? problem.title);
    this.status = problem.status;
    this.problem = problem;
  }
}

let token: string | null = null;

/** Optional static bearer token (``API_TOKEN`` on the server). */
export function setApiToken(value: string | null): void {
  token = value;
}

function headers(): HeadersInit {
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export const client = createApiClient({ baseUrl: "", headers: headers() });

async function parse<T>(response: Response): Promise<T> {
  if (!response.ok) {
    let problem: Problem = { title: response.statusText || "Request failed", status: response.status };
    try {
      problem = { ...problem, ...((await response.json()) as Partial<Problem>) };
    } catch {
      /* non-JSON error body */
    }
    throw new ApiError(problem);
  }
  if (response.status === 204) return undefined as T;
  return (await response.json()) as T;
}

/** GET a JSON resource below /api/v1 (path without the prefix). */
export async function apiGet<T>(path: string, params?: Record<string, string | number | boolean | undefined>): Promise<T> {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(params ?? {})) {
    if (value !== undefined) query.set(key, String(value));
  }
  const suffix = query.size ? `?${query.toString()}` : "";
  return parse<T>(await fetch(`${API_BASE}${path}${suffix}`, { headers: headers() }));
}

export async function apiSend<T>(method: "POST" | "PATCH" | "DELETE", path: string, body?: unknown): Promise<T> {
  return parse<T>(
    await fetch(`${API_BASE}${path}`, {
      method,
      headers: { ...headers(), ...(body === undefined ? {} : { "Content-Type": "application/json" }) },
      body: body === undefined ? undefined : JSON.stringify(body),
    }),
  );
}

/** Pre-computed view model by key (`view.overview`, `view.dimension.modularity`, …). */
export function getView<T>(analysisId: string, viewKey: string): Promise<T> {
  return apiGet<T>(`/analyses/${encodeURIComponent(analysisId)}/views/${viewKey}`);
}
