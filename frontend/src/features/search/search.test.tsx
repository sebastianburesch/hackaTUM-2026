/** FE-13 acceptance against the recorded API (MSW): ⌘K → type → keyboard select → entity drawer. */
import { fireEvent, render, screen, within } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";

import { createQueryClient, Providers } from "../../app/providers";
import { buildRoutes } from "../../app/router";
import { server } from "../../mocks/server";
import { fuzzyScore } from "./CommandPalette";

beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe("FE-13 search", () => {
  it("finds a file and opens it with the keyboard", async () => {
    const router = createMemoryRouter(buildRoutes(), { initialEntries: ["/projects/demo-project/a/demo-analysis/findings"] });
    render(
      <Providers client={createQueryClient()}>
        <RouterProvider router={router} />
      </Providers>,
    );
    await screen.findByRole("heading", { name: "Findings" });
    fireEvent.keyDown(window, { key: "k", ctrlKey: true });
    const input = await screen.findByRole("combobox");
    fireEvent.change(input, { target: { value: "OrderService" } });
    const list = screen.getByRole("listbox");
    const option = await within(list).findByRole("option", { name: /^OrderService\.java/ });
    fireEvent.click(option);
    expect(router.state.location.search).toContain("entity=file%3Asrc%2Fmain%2Fjava%2Fde%2Fexample%2Fshop%2Forder%2FOrderService.java");
    expect(fuzzyScore("Architektur", "arch")).toBe(0);
    expect(fuzzyScore("Maßnahmenplan", "mnp")).not.toBeNull();
    expect(fuzzyScore("Security", "xyz")).toBeNull();
  }, 20_000);
});
