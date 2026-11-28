/** FE-11 acceptance against the recorded API (MSW): safety promise, AI cost counter with request preview, metric search. */
import { fireEvent, render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";

import { createQueryClient, Providers } from "../../app/providers";
import { buildRoutes } from "../../app/router";
import { server } from "../../mocks/server";

beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe("FE-11 methodology", () => {
  it("shows the safety promise, LLM previews when disabled and filters metrics", async () => {
    const router = createMemoryRouter(buildRoutes(), { initialEntries: ["/projects/demo-project/a/demo-analysis/methodology"] });
    render(
      <Providers client={createQueryClient()}>
        <RouterProvider router={router} />
      </Providers>,
    );
    expect(await screen.findByText(/Es wurde kein Code des analysierten Repo/)).toBeInTheDocument();
    expect(screen.getByText(/LLM ausgeschaltet/)).toBeInTheDocument();
    expect(await screen.findByText(/vorbereitete Anfragen ansehen/)).toBeInTheDocument();
    fireEvent.change(screen.getByLabelText("Kennzahl suchen …"), { target: { value: "abstrakt" } });
    expect(screen.getByText("Abstraktheit", { selector: "span" })).toBeInTheDocument();
  }, 20_000);
});
