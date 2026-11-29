/** Erosion forensics (CCR-0142) against the recorded API (MSW): ranking, detail with both certificates, drawer line, wording. */
import { fireEvent, screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";

import texts from "../../locales/en/erosion.json";
import recorded from "../../mocks/fixtures/erosion.json";
import { A, renderAt, withMockServer } from "../../mocks/render";
import { server } from "../../mocks/server";

withMockServer();

const FP = "c9514daed081a9bc";

function strings(value: unknown): string[] {
  if (typeof value === "string") return [value];
  if (value && typeof value === "object") return Object.values(value).flatMap(strings);
  return [];
}

describe("erosion forensics", () => {
  it("never uses causal wording", () => {
    for (const text of strings(texts)) expect(text).not.toMatch(/\b(caus\w*|cost\w*|blame\w*|fault\w*)\b/i);
  });

  it("lists the erosion objects with their birth and opens the detail", async () => {
    renderAt(`${A}/erosion`);
    expect(await screen.findByText("Erosion forensics")).toBeInTheDocument();
    const row = (await screen.findByText("order ⇄ payment")).closest("tr") as HTMLElement;
    expect(within(row).getByText("module cycle")).toBeInTheDocument();
    expect(within(row).getByText("descriptive")).toBeInTheDocument();
    fireEvent.click(row);
    expect(await screen.findByRole("heading", { name: "First appeared" })).toBeInTheDocument();
    expect(screen.getByText("Unchanged since it first appeared.")).toBeInTheDocument();
    expect(screen.getByText("Boundary bug fixes per 100 file-months")).toBeInTheDocument();
    expect(screen.getByText("fix: handle missing orders in payment")).toBeInTheDocument();
  }, 20_000);

  it("shows the headline and both certificates when the erosion grew", async () => {
    const [base] = recorded.objects;
    if (!base) throw new Error("recorded erosion fixture has no object");
    const grown = {
      ...base,
      claim: "strong",
      claimParams: { year: 2023, file: "src/a.py", line: 2, n: 14, rrBefore: 3.1, rrControl: 2.4, date: "2023-02-01" },
      lineage: { ...base.currentForm, pr: { number: 12, url: "https://github.com/acme/shop/pull/12" } },
      growth: [{ snapshot: base.currentForm.commit, nodesBefore: 2, nodesAfter: 3 }],
    };
    server.use(http.get("/api/v1/analyses/:aid/erosion", () => HttpResponse.json({ ...recorded, headline: FP, objects: [grown] })));
    renderAt(`${A}/erosion?object=${FP}`);
    expect((await screen.findAllByText(/since then 14 bug fixes had to change code on both sides of it: 3.1× as often as before/)).length).toBeGreaterThan(0);
    expect(screen.getByText("Current shape since")).toBeInTheDocument();
    expect(screen.getByText("2 → 3 nodes")).toBeInTheDocument();
    expect(screen.getAllByRole("link", { name: /PR #12/ })[0]).toHaveAttribute("href", "https://github.com/acme/shop/pull/12");
  }, 20_000);

  it("adds a line to the drawer of an erosion finding", async () => {
    renderAt(`${A}/findings?finding=${FP}`);
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText(/0 bug fixes across this boundary since/)).toBeInTheDocument();
    expect(within(dialog).getByRole("link", { name: "Open in erosion forensics" })).toHaveAttribute("href", `${A}/erosion?object=${FP}`);
  }, 20_000);
});
