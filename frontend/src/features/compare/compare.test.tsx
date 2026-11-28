/** FE-10 acceptance against the recorded API: snapshot pickers, verdict, waterfall, findings and metrics. */
import { screen } from "@testing-library/react";

import comparison from "../../mocks/fixtures/compare.json";
import { A, renderAt, withMockServer } from "../../mocks/render";

withMockServer();

describe("FE-10 compare", () => {
  it("compares two snapshots of the analysis", async () => {
    renderAt(`${A}/compare`);
    expect(await screen.findByText("What moved the score")).toBeInTheDocument();
    expect(screen.getByText(comparison.verdict.reasoning)).toBeInTheDocument();
    expect(screen.getByText("Worsened")).toBeInTheDocument();
    expect(screen.getByRole("tab", { name: `New (${comparison.findingCounts.new})` })).toBeInTheDocument();
    expect(screen.getByText("Metrics")).toBeInTheDocument();
  }, 20_000);
});
