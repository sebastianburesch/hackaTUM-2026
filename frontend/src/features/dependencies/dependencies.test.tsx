/** FE-17 acceptance against the recorded API: dependency table with outdated share and major lag. */
import { screen } from "@testing-library/react";

import { A, renderAt, withMockServer } from "../../mocks/render";

withMockServer();

describe("FE-17 dependencies", () => {
  it("lists the dependencies", async () => {
    renderAt(`${A}/dependencies`);
    expect(await screen.findByText("Mean major lag")).toBeInTheDocument();
    expect(screen.getAllByText("org.springframework.boot:spring-boot-starter-web").length).toBeGreaterThan(0);
  }, 20_000);
});
