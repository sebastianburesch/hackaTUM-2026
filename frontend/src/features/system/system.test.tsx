/** FE-15 acceptance against the recorded API (MSW): multi-repo project → system view → contract with lines. */
import { fireEvent, render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";

import { createQueryClient, Providers } from "../../app/providers";
import { buildRoutes } from "../../app/router";
import { server } from "../../mocks/server";

beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe("FE-15 system view", () => {
  it("shows repos, opens a REST connection with its contracts and lists system findings", async () => {
    const router = createMemoryRouter(buildRoutes(), { initialEntries: ["/projects/demo-system-project/a/demo-system-analysis/system"] });
    render(
      <Providers client={createQueryClient()}>
        <RouterProvider router={router} />
      </Providers>,
    );
    const edge = await screen.findByRole("button", { name: /^frontend → backend: REST/ });
    fireEvent.click(edge);
    expect(await screen.findByText("GET /api/owners")).toBeInTheDocument();
    expect(screen.getByText("owner-api.service.ts:13", { exact: false })).toBeInTheDocument();
    expect(router.state.location.search).toContain("edge=http");
    expect(screen.getAllByText(/^Broken contract across repositories/).length).toBeGreaterThan(0);
  });
});
