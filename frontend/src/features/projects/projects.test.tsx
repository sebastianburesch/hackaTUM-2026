/** FE-01 acceptance against the recorded API (MSW): projects → re-analyse → run page → open result. */
import { fireEvent, render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";

import { createQueryClient, Providers } from "../../app/providers";
import { buildRoutes } from "../../app/router";
import { server } from "../../mocks/server";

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

describe("FE-01 projects & run", () => {
  it("re-analyses a project and follows the run to the result", async () => {
    const router = renderAt("/");
    expect(await screen.findByText("Shop (layered-java)")).toBeInTheDocument();
    const [reanalyse] = screen.getAllByRole("button", { name: /Neu analysieren/ });
    if (reanalyse) fireEvent.click(reanalyse);
    expect(await screen.findByRole("list", { name: "Stufen" })).toBeInTheDocument();
    expect(router.state.location.pathname).toMatch(/^\/runs\//);
    expect(await screen.findByRole("link", { name: /Ergebnis öffnen/ })).toHaveAttribute("href", "/projects/demo-project/a/demo-analysis");
  });

  it("validates repository URLs live and prefills examples", async () => {
    renderAt("/projects/new?example=petclinic");
    expect(await screen.findByDisplayValue("Spring Petclinic")).toBeInTheDocument();
    expect(screen.getByText("spring-petclinic/spring-petclinic-angular")).toBeInTheDocument();
    const [first] = screen.getAllByLabelText("Repository-URL");
    if (first) fireEvent.change(first, { target: { value: "http://github.com/a/b" } });
    expect(screen.getByText("Nur https:// ist erlaubt.")).toBeInTheDocument();
  });
});
