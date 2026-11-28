/** FE-14 acceptance against the recorded API (MSW): entity flow through the layers, leak marked; impact on the file graph. */
import { render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";

import { createQueryClient, Providers } from "../../app/providers";
import { buildRoutes } from "../../app/router";
import { server } from "../../mocks/server";

beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe("FE-14 data flow", () => {
  it("shows the Order flow with layers, endpoints and the entity leak", async () => {
    const router = createMemoryRouter(buildRoutes(), { initialEntries: ["/projects/demo-project/a/demo-analysis/dataflow"] });
    render(
      <Providers client={createQueryClient()}>
        <RouterProvider router={router} />
      </Providers>,
    );
    expect(await screen.findByRole("list", { name: "Schichten" })).toBeInTheDocument();
    expect(screen.getAllByLabelText("Entity-Leak").length).toBeGreaterThan(0);
    expect(screen.getByText("/api/orders/{}", { exact: false })).toBeInTheDocument();
    expect(await screen.findByRole("button", { name: /Pfad in der Modulkarte zeigen/ })).toBeInTheDocument();
  });
});
