/** FE-07 acceptance against the recorded API: key developers and module knowledge, no care tab. */
import { screen } from "@testing-library/react";

import { A, renderAt, withMockServer } from "../../mocks/render";

withMockServer();

describe("FE-07 team", () => {
  it("shows the module knowledge table", async () => {
    renderAt(`${A}/team`);
    expect((await screen.findAllByRole("table")).length).toBeGreaterThan(0);
    expect(screen.queryByText(/Style consistency/)).toBeNull();
  }, 20_000);
});
