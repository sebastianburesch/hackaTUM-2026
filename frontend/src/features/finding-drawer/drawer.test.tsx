/** FE-12 acceptance against the recorded API (MSW): drawer → code with IDE links → "Im Graph zeigen" keeps it open. */
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { createMemoryRouter, RouterProvider } from "react-router";

import { createQueryClient, Providers } from "../../app/providers";
import { buildRoutes } from "../../app/router";
import { server } from "../../mocks/server";
import { IDE_STORAGE_KEY } from "../../lib/ide";
import recorded from "../../mocks/fixtures/origin/c9514daed081a9bc.json";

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
    expect(await within(dialog).findByText("Fix")).toBeInTheDocument();
    expect(within(dialog).getByText("Dependency inversion")).toBeInTheDocument();
    expect(within(dialog).getByText("Why?")).toBeInTheDocument();
    expect(within(dialog).getByRole("link", { name: "VS Code" })).toHaveAttribute("href", "vscode://file/home/me/shop/src/main/java/de/example/shop/order/OrderService.java:4:1");
    fireEvent.click(within(dialog).getByRole("button", { name: /Show in graph/ }));
    await waitFor(() => expect(router.state.location.pathname).toBe("/projects/demo-project/a/demo-analysis/architecture"));
    expect(router.state.location.search).toContain("finding=c9514daed081a9bc");
    expect(router.state.location.search).toContain("focus=");
  }, 20_000);
});

describe("birth certificate", () => {
  const FP = "c9514daed081a9bc";
  const drawerAt = (fp: string) => renderAt(`/projects/demo-project/a/demo-analysis/findings?finding=${fp}`);
  const origin = (body: object) => server.use(http.get("/api/v1/analyses/:aid/findings/:fp/origin", () => HttpResponse.json(body)));
  const commit = (sha: string, date: string, subject: string) => ({ sha, date, subject, authorId: "author:5ff860bf1190", url: `https://github.com/acme/shop/commit/${sha}` });

  it("exact: names the commit and links the pull request", async () => {
    const birth = commit("b".repeat(40), "2024-03-01T10:00:00Z", "b uses a");
    const merge = commit("c".repeat(40), "2024-03-02T10:00:00Z", "Merge pull request #12 from dev/feature");
    origin({ ...recorded, commit: birth, mergeCommit: merge, pr: { number: 12, url: "https://github.com/acme/shop/pull/12" } });
    drawerAt(FP);
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText("Birth certificate")).toBeInTheDocument();
    expect(await within(dialog).findByText("bbbbbbbb")).toBeInTheDocument();
    expect(within(dialog).getByText("Merged in")).toBeInTheDocument();
    expect(within(dialog).getByRole("link", { name: /PR #12/ })).toHaveAttribute("href", "https://github.com/acme/shop/pull/12");
    expect(within(dialog).getByText("high confidence")).toBeInTheDocument();
    expect(within(dialog).getAllByText("by 5ff860").length).toBeGreaterThan(0); // pseudonym, never an e-mail
  }, 20_000);

  it("window: shows the range and the candidate commits", async () => {
    const [before, after] = recorded.window;
    origin({
      ...recorded,
      status: "window",
      method: "snapshot_window",
      confidence: "low",
      commit: null,
      mergeCommit: null,
      window: [before, after],
      candidates: [commit("d".repeat(40), "2024-05-01T10:00:00Z", "feat: order export"), commit("e".repeat(40), "2024-04-01T10:00:00Z", "refactor: payments")],
      notes: ["mirror_missing", "multiple_candidates"],
    });
    drawerAt(FP);
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText(/Appeared between 119a28a3 .* and b56b4898/)).toBeInTheDocument();
    expect(within(dialog).getByText("feat: order export")).toBeInTheDocument();
    expect(within(dialog).getByText("refactor: payments")).toBeInTheDocument();
    expect(within(dialog).getByText(/no longer cached/)).toBeInTheDocument();
  }, 20_000);

  it("not applicable: one sentence, no commit", async () => {
    drawerAt("1b36d74157299337");
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText(/describes the history itself/)).toBeInTheDocument();
    expect(within(dialog).queryByText("Introduced in")).not.toBeInTheDocument();
  }, 20_000);
});
