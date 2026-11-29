/** Minimal read-only RepoMonitor API client (Node `http(s)`, works on VS Code 1.68 / Node 16 without global fetch). */
import * as http from "node:http";
import * as https from "node:https";

export class ApiError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(message);
  }
}

export interface Api {
  get<T>(path: string, query?: Record<string, string | number | undefined>): Promise<T>;
  post<T>(path: string, body: unknown): Promise<T>;
  reportUrl(path: string): string;
}

export function createApi(serverUrl: string, token: string | undefined): Api {
  const base = serverUrl.replace(/\/+$/, "");
  const request = <T>(method: "GET" | "POST", path: string, body?: unknown, query?: Record<string, string | number | undefined>): Promise<T> =>
    new Promise((resolve, reject) => {
      const url = new URL(`${base}/api/v1${path}`);
      for (const [k, v] of Object.entries(query ?? {})) if (v !== undefined) url.searchParams.set(k, String(v));
      const payload = body === undefined ? undefined : Buffer.from(JSON.stringify(body));
      const lib = url.protocol === "https:" ? https : http;
      const req = lib.request(
        url,
        {
          method,
          headers: {
            Accept: "application/json",
            ...(token ? { Authorization: `Bearer ${token}` } : {}),
            ...(payload ? { "Content-Type": "application/json", "Content-Length": String(payload.length) } : {}),
          },
          timeout: 30_000,
        },
        (res) => {
          const chunks: Buffer[] = [];
          res.on("data", (c: Buffer) => chunks.push(c));
          res.on("end", () => {
            const text = Buffer.concat(chunks).toString("utf8");
            if ((res.statusCode ?? 500) >= 400) {
              let detail = res.statusMessage ?? "request failed";
              try {
                const problem = JSON.parse(text) as { detail?: string; title?: string };
                detail = problem.detail ?? problem.title ?? detail;
              } catch {
                /* not JSON */
              }
              reject(new ApiError(res.statusCode ?? 500, detail));
              return;
            }
            try {
              resolve((text ? JSON.parse(text) : undefined) as T);
            } catch (error) {
              reject(error as Error);
            }
          });
        },
      );
      req.on("timeout", () => req.destroy(new Error("timeout")));
      req.on("error", reject);
      if (payload) req.write(payload);
      req.end();
    });
  return {
    get: (path, query) => request("GET", path, undefined, query),
    post: (path, body) => request("POST", path, body),
    reportUrl: (path) => `${base}${path}`,
  };
}
