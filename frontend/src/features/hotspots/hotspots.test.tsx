/** FE-04 acceptance against the recorded API (MSW): Pareto statement, treemap, ranking, calibration. */
import { render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";

import { createQueryClient, Providers } from "../../app/providers";
import { buildRoutes } from "../../app/router";
import hotspots from "../../mocks/fixtures/views/view.hotspots.json";
import { server } from "../../mocks/server";

beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe("FE-04 hotspots", () => {
  it("shows pareto statement, treemap, ranking and calibration", async () => {
    const router = createMemoryRouter(buildRoutes(), { initialEntries: ["/projects/demo-project/a/demo-analysis/hotspots"] });
    render(
      <Providers client={createQueryClient()}>
        <RouterProvider router={router} />
      </Providers>,
    );
    expect(await screen.findByText(hotspots.paretoStatement)).toBeInTheDocument();
    expect(await screen.findByRole("img", { name: /Die größten Hotspots: Payment/ })).toBeInTheDocument();
    expect(screen.getByText("Kalibrierung")).toBeInTheDocument();
    expect(screen.getByText(/Bugfix-Commits im Testfenster/)).toBeInTheDocument();
  });
});
