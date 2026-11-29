/**
 * Typed RepoScope API client, generated from the backend's OpenAPI schema (Abschnitt 16.2).
 * Regenerate with `make api-client` – never edit `schema.d.ts` by hand.
 */
import createClient, { type ClientOptions } from "openapi-fetch";

import type { components, paths } from "./schema";

export type { components, paths };
export type Schemas = components["schemas"];

export function createApiClient(options: ClientOptions = {}) {
  return createClient<paths>({ baseUrl: "", ...options });
}

export type ApiClient = ReturnType<typeof createApiClient>;
