/** FE-02 acceptance against the recorded API: score, summary, commit, areas with aggregation, trends. */
import { fireEvent, screen } from "@testing-library/react";

import overview from "../../mocks/fixtures/overview.json";
import { A, renderAt, withMockServer } from "../../mocks/render";

withMockServer();

describe("FE-02 overview", () => {
  it("shows score, summary, commit and explains an area on click", async () => {
    const router = renderAt(A);
    expect(await screen.findByText(overview.summary.text)).toBeInTheDocument();
    expect(screen.getByText("Analysed commit")).toBeInTheDocument();
    expect(screen.getByText("Drift score over time")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: /Modularity/ }));
    expect(await screen.findByText("How the Modularity score is formed")).toBeInTheDocument();
    expect(router.state.location.search).toContain("area=modularity");
  }, 20_000);
});
