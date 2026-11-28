/** FE-12 acceptance against the recorded API (MSW): drawer → code with IDE links → "Im Graph zeigen" keeps it open. */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";

import { createQueryClient, Providers } from "../../app/providers";
import { buildRoutes } from "../../app/router";
import { server } from "../../mocks/server";
import { IDE_STORAGE_KEY } from "./ide-links";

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

describe("FE-12 finding drawer", () => {
  it("shows facts, fix, why, IDE links and focuses the graph", async () => {
    localStorage.setItem(IDE_STORAGE_KEY, JSON.stringify({ paths: { "layered-java": "/home/me/shop" } }));
    const router = renderAt("/projects/demo-project/a/demo-analysis/findings?finding=c9514daed081a9bc");
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText("Lösung")).toBeInTheDocument();
    expect(within(dialog).getByText("Dependency Inversion")).toBeInTheDocument();
    expect(within(dialog).getByText("Warum?")).toBeInTheDocument();
    expect(within(dialog).getByRole("link", { name: "VS Code" })).toHaveAttribute("href", "vscode://file/home/me/shop/src/main/java/de/example/shop/order/OrderService.java:4:1");
    fireEvent.click(within(dialog).getByRole("button", { name: /Im Graph zeigen/ }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/projects/demo-project/a/demo-analysis/architecture"));
    expect(router.state.location.search).toContain("finding=c9514daed081a9bc");
    expect(router.state.location.search).toContain("focus=");
  }, 20_000);
});
