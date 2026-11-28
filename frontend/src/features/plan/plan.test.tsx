/** FE-09 acceptance against the recorded API (MSW): plan with grade path → simulator recomputes live. */
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";

import { createQueryClient, Providers } from "../../app/providers";
import { buildRoutes } from "../../app/router";
import measures from "../../mocks/fixtures/measures.json";
import { server } from "../../mocks/server";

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

describe("FE-09 plan & simulator", () => {
  it("lists measures and opens the simulator, which recomputes metrics", async () => {
    const router = createMemoryRouter(buildRoutes(), { initialEntries: ["/projects/demo-project/a/demo-analysis/plan"] });
    render(
      <Providers client={createQueryClient()}>
        <RouterProvider router={router} />
      </Providers>,
    );
    expect(await screen.findByText(measures[0]?.measure.title ?? "")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Refactoring-Simulator/ }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/projects/demo-project/a/demo-analysis/simulator"));
    const statement = await screen.findByText(/sinkt die Propagation Cost von/);
    const [first] = screen.getAllByRole("checkbox");
    if (first) fireEvent.click(first);
    expect(statement.textContent).toMatch(/Wenn wir diese \d+ Kanten? kappen/);
  }, 20_000);
});
