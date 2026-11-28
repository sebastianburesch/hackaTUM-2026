/** FE-04 acceptance against the recorded API: change and complexity hotspots as two treemaps. */
import { screen } from "@testing-library/react";

import hotspots from "../../mocks/fixtures/views/view.hotspots.json";
import { A, renderAt, withMockServer } from "../../mocks/render";

withMockServer();

describe("FE-04 hotspots", () => {
  it("shows both treemaps and highlights the pareto statement", async () => {
    renderAt(`${A}/hotspots`);
    expect(await screen.findByText("Change hotspots")).toBeInTheDocument();
    expect(screen.getByText("Complexity hotspots")).toBeInTheDocument();
    if (hotspots.paretoStatement) expect(screen.getByText(hotspots.paretoStatement)).toBeInTheDocument();
    expect(screen.getByRole("img", { name: /Treemap by changes/ })).toBeInTheDocument();
  }, 20_000);
});
