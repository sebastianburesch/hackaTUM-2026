/** FE-02 acceptance against the recorded API (MSW): 5-second view, tour on first visit, clickable summary refs. */
import { fireEvent, render, screen, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";

import { createQueryClient, Providers } from "../../app/providers";
import { buildRoutes } from "../../app/router";
import overview from "../../mocks/fixtures/overview.json";
import { server } from "../../mocks/server";
import { TOUR_STORAGE_KEY } from "./Tour";

beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterEach(() => {
  server.resetHandlers();
  localStorage.clear();
});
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

describe("FE-02 overview", () => {
  it("shows grade, verdict, five fix-first cards, plan teaser and the tour", async () => {
    const router = renderAt("/projects/demo-project/a/demo-analysis");
    expect(await screen.findByText(overview.hero.gradeLabel)).toBeInTheDocument();
    const fixFirst = screen.getByText("Zuerst beheben").closest("section");
    expect(fixFirst).not.toBeNull();
    expect(within(fixFirst as HTMLElement).getAllByRole("button")).toHaveLength(5);
    expect(screen.getByText(overview.planTeaser.statement.split(" (")[0] ?? "", { exact: false })).toBeInTheDocument();

    const tour = screen.getByRole("dialog", { name: "Geführte Tour" });
    fireEvent.click(within(tour).getByRole("button", { name: "Nicht mehr zeigen" }));
    expect(localStorage.getItem(TOUR_STORAGE_KEY)).toBe("done");

    // A finding reference in the management summary opens the drawer via the URL.
    const summary = screen.getByRole("list", { name: "Management-Zusammenfassung" });
    const [firstFindingRef] = within(summary).getAllByRole("button", { name: /^Finding / });
    if (firstFindingRef) fireEvent.click(firstFindingRef);
    expect(router.state.location.search).toContain("finding=");
  });
});
