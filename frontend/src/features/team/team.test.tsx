/** FE-07 acceptance against the recorded API (MSW): truck factor, knowledge map, care tab with dependencies. */
import { fireEvent, render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";

import { createQueryClient, Providers } from "../../app/providers";
import { buildRoutes } from "../../app/router";
import { server } from "../../mocks/server";

beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe("FE-07 team & care", () => {
  it("shows truck factor and switches to care with dependencies", async () => {
    const router = createMemoryRouter(buildRoutes(), { initialEntries: ["/projects/demo-project/a/demo-analysis/team"] });
    render(
      <Providers client={createQueryClient()}>
        <RouterProvider router={router} />
      </Providers>,
    );
    expect(await screen.findByRole("list", { name: "Wissenskarte" })).toBeInTheDocument();
    expect(screen.getByText("Module mit Truck Factor 1")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Pflege" }));
    expect(await screen.findByText("org.springframework.boot:spring-boot-starter-web")).toBeInTheDocument();
    expect(router.state.location.search).toContain("tab=care");
  });
});
