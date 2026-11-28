/** FE-03 acceptance against the recorded API (MSW): style banner, graph with cycle edges, view switch. */
import { fireEvent, render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";

import { createQueryClient, Providers } from "../../app/providers";
import { buildRoutes } from "../../app/router";
import { server } from "../../mocks/server";
import { hiddenCoupling } from "./api";

beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

function renderAt(path: string) {
  const router = createMemoryRouter(buildRoutes(), { initialEntries: [path] });
  render(
    <Providers client={createQueryClient()}>
      <RouterProvider router={router} />
    </Providers>,
  );
  return router;
}

describe("FE-03 architecture", () => {
  it("shows style banner, the module graph with the cycle and switches to DSM", async () => {
    const router = renderAt("/projects/demo-project/a/demo-analysis/architecture?focus=module:order");
    expect(await screen.findByText("Schichtenarchitektur")).toBeInTheDocument();
    expect(await screen.findByRole("img", { name: /order → payment \(Zyklus\)/ })).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "DSM" }));
    expect(await screen.findByRole("table", { name: "Abhängigkeitsmatrix (DSM)" })).toBeInTheDocument();
    expect(router.state.location.search).toContain("view=dsm");
  });

  it("derives hidden coupling only between modules without an import edge", () => {
    const fg = {
      modules: ["module:a", "module:b", "module:c"],
      moduleOf: [0, 1, 2],
      paths: ["a", "b", "c"],
      edges: [[0, 1, 1]],
      productEdges: [],
      tests: [],
      summarized: false,
      cochange: { 0: [{ index: 1, probability: 0.9 }, { index: 2, probability: 0.7 }] },
    };
    expect(hiddenCoupling(fg as never)).toEqual([{ source: "module:a", target: "module:c", probability: 0.7 }]);
  });
});
