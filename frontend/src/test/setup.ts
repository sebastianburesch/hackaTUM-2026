import "@testing-library/jest-dom/vitest";
import "../lib/i18n";

// The app fetches relative URLs (`/api/v1/...`); Node's fetch needs absolute ones. Resolve them against the
// jsdom origin so MSW (src/mocks/server.ts) can intercept them.
const nativeFetch = globalThis.fetch.bind(globalThis);
globalThis.fetch = (input: RequestInfo | URL, init?: RequestInit) =>
  nativeFetch(typeof input === "string" && input.startsWith("/") ? new URL(input, window.location.origin).toString() : input, init);
