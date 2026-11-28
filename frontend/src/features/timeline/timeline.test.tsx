/** FE-08 acceptance against the recorded API (MSW): drift status, module drift, snapshots with compare links. */
import { render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";

import { createQueryClient, Providers } from "../../app/providers";
import { buildRoutes } from "../../app/router";
import { server } from "../../mocks/server";
import { parseCutoff } from "./Page";

// jsdom has neither ResizeObserver nor canvas; ECharts (via ChartFrame) only needs the observer to exist.
class NoopResizeObserver {
  observe() {}
  unobserve() {}
  disconnect() {}
}
beforeAll(() => {
  globalThis.ResizeObserver ??= NoopResizeObserver as unknown as typeof ResizeObserver;
  server.listen({ onUnhandledRequest: "error" });
});
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe("FE-08 timeline", () => {
  it("shows drift status and lets a snapshot be compared with HEAD", async () => {
    const router = createMemoryRouter(buildRoutes(), { initialEntries: ["/projects/demo-project/a/demo-analysis/timeline"] });
    render(
      <Providers client={createQueryClient()}>
        <RouterProvider router={router} />
      </Providers>,
    );
    expect(await screen.findByText("Drift seit dem Stichtag")).toBeInTheDocument();
    expect(screen.getByText("Drift pro Modul")).toBeInTheDocument();
    const compare = await screen.findAllByRole("link", { name: "Mit HEAD vergleichen" });
    expect(compare[0]).toHaveAttribute("href", expect.stringMatching(/^\/projects\/demo-project\/compare\?base=[0-9a-f]{40}&head=a8a0c37e/));
    expect(parseCutoff("01.03.2025")).toBe("2025-03-01T00:00:00Z");
  }, 20_000);
});
