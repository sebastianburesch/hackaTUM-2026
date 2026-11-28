/** FE-06 acceptance: data status with coverage gaps (MSW) and advisory lookup for SEC findings. */
import { render, screen } from "@testing-library/react";
import { createMemoryRouter, RouterProvider } from "react-router";

import { createQueryClient, Providers } from "../../app/providers";
import { buildRoutes } from "../../app/router";
import type { FindingOut } from "../../lib/api";
import { server } from "../../mocks/server";
import { vulnerabilityFor, type Vulnerability } from "./shared";

beforeAll(() => server.listen({ onUnhandledRequest: "error" }));
afterEach(() => server.resetHandlers());
afterAll(() => server.close());

describe("FE-06 security", () => {
  it("shows the data status and its gaps", async () => {
    const router = createMemoryRouter(buildRoutes(), { initialEntries: ["/projects/demo-project/a/demo-analysis/security"] });
    render(
      <Providers client={createQueryClient()}>
        <RouterProvider router={router} />
      </Providers>,
    );
    expect(await screen.findByText("Datenstand")).toBeInTheDocument();
    expect(screen.getByText("OSV im Fixture nicht abgefragt")).toBeInTheDocument();
    expect(screen.getByText("Keine bekannten Schwachstellen.")).toBeInTheDocument();
  });

  it("matches a SEC finding to its advisory by alias", () => {
    const vuln = { osvId: "GHSA-1", aliases: ["CVE-2024-1"], manifest: null } as unknown as Vulnerability;
    const finding = { tags: [], title: "Bekannte Schwachstelle CVE-2024-1", facts: [], primarySpan: null } as unknown as FindingOut;
    expect(vulnerabilityFor(finding, [vuln])).toBe(vuln);
  });
});
