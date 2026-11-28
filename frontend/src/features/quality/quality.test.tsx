/** FE-05 acceptance against the recorded API: duplication, lint by severity, tests (never "coverage"). */
import { screen } from "@testing-library/react";

import { A, renderAt, withMockServer } from "../../mocks/render";

withMockServer();

describe("FE-05 quality & testing", () => {
  it("shows duplication, lint, tests and dead code", async () => {
    renderAt(`${A}/quality`);
    expect(await screen.findByText("Duplicated lines")).toBeInTheDocument();
    expect(screen.getByText("Lint density")).toBeInTheDocument();
    expect(screen.getByText("Style consistency")).toBeInTheDocument();
    expect(screen.getByText("Code changes with test changes")).toBeInTheDocument();
    expect(screen.getByText(/Dead-code candidates/)).toBeInTheDocument();
  }, 20_000);
});
