/** B5 smoke test: the shell renders the skeleton report from the recorded REAL API responses (MSW). */
import { render, screen, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";

import { server } from "../mocks/server";
import { FeaturePlaceholder } from "../ui";
import { createQueryClient, Providers } from "./providers";
import { buildRoutes } from "./router";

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

describe("app shell", () => {
  it("lists the demo projects", async () => {
    renderAt("/");
    expect(await screen.findByText("Shop (layered-java)")).toBeInTheDocument();
    expect(screen.getByText("Petshop (System)")).toBeInTheDocument();
  });

  it("redirects a project to its newest analysis and shows the overview", async () => {
    const router = renderAt("/projects/demo-project");
    expect(await screen.findByText("Analysed commit")).toBeInTheDocument();
    expect(router.state.location.pathname).toBe("/projects/demo-project/a/demo-analysis");
    // every pipeline step is implemented, so the recorded analysis carries no stub badge any more
    expect(screen.queryByText("Stub data")).toBeNull();
    const nav = screen.getByRole("navigation", { name: "Analysis" });
    expect(within(nav).getByRole("link", { name: /Architecture/ })).toHaveAttribute("href", "/projects/demo-project/a/demo-analysis/architecture");
    // System view only for system analyses.
    expect(within(nav).queryByRole("link", { name: /^System$/ })).toBeNull();
  });

  it("opens the finding drawer from the URL", async () => {
    renderAt("/projects/demo-project/a/demo-analysis/findings?finding=c9514daed081a9bc");
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText("Facts")).toBeInTheDocument();
  });

  it("renders the placeholder of modules that are not built yet", () => {
    // All FE modules are built now; the placeholder stays available for new features.
    render(
      <Providers client={createQueryClient()}>
        <FeaturePlaceholder module="fe-99" title="New" />
      </Providers>,
    );
    expect(screen.getByText("Under construction")).toBeInTheDocument();
  });

  it("shows the system navigation for system analyses", async () => {
    renderAt("/projects/demo-system-project/a/demo-system-analysis");
    const nav = await screen.findByRole("navigation", { name: "Analysis" });
    expect(await within(nav).findByRole("link", { name: /^System$/ })).toBeInTheDocument();
  });
});
