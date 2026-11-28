/** FE-05 acceptance against the recorded API (MSW): risk profile, lint mode and the "keine Coverage" rule. */
import { render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";

import { createQueryClient, Providers } from "../../app/providers";
import { buildRoutes } from "../../app/router";
import { server } from "../../mocks/server";

beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe("FE-05 quality", () => {
  it("never shows a coverage number without imported data", async () => {
    const router = createMemoryRouter(buildRoutes(), { initialEntries: ["/projects/demo-project/a/demo-analysis/quality"] });
    render(
      <Providers client={createQueryClient()}>
        <RouterProvider router={router} />
      </Providers>,
    );
    expect(await screen.findByRole("list", { name: "Risikoprofile" })).toBeInTheDocument();
    expect(screen.getByText("Neutrale Baseline-Konfiguration (Repo hat keine eigene)")).toBeInTheDocument();
    expect(screen.getByText("Keine Coverage-Daten importiert")).toBeInTheDocument();
    expect(screen.getAllByText(/keine Cov/).length).toBeGreaterThan(0);
  });
});
