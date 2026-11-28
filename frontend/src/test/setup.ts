import "@testing-library/jest-dom/vitest";
import "../lib/i18n";

// The app fetches relative URLs (`/api/v1/...`); Node's fetch needs absolute ones. Resolve them against the
// jsdom origin so MSW (src/mocks/server.ts) can intercept them.
const nativeFetch = globalThis.fetch.bind(globalThis);
globalThis.fetch = (input: RequestInfo | URL, init?: RequestInit) =>
  nativeFetch(typeof input === "string" && input.startsWith("/") ? new URL(input, window.location.origin).toString() : input, init);

// Page-level tests render lazy routes against MSW; under parallel load the default 1 s for `findBy*` is too short.
import { configure } from "@testing-library/react";

configure({ asyncUtilTimeout: 10_000 });

// jsdom has no ResizeObserver; Radix primitives and the charts observe their size.
class NoopResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}
globalThis.ResizeObserver ??= NoopResizeObserver as unknown as typeof ResizeObserver;
