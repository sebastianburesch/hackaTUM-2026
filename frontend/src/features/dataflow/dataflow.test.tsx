/** FE-14 acceptance against the recorded API: layers and endpoints; an endpoint opens its code. */
import { fireEvent, screen, within } from "@testing-library/react";

import { A, renderAt, withMockServer } from "../../mocks/render";

withMockServer();

describe("FE-14 data flow", () => {
  it("shows the layers and opens the code of an endpoint", async () => {
    renderAt(`${A}/dataflow`);
    expect(await screen.findByRole("list", { name: /layer/i })).toBeInTheDocument();
    const endpoint = screen.getAllByText("/api/orders/{}", { exact: false })[0];
    fireEvent.click(endpoint as HTMLElement);
    const dialog = await screen.findByRole("dialog");
    expect(await within(dialog).findByText("Set up IDE links")).toBeInTheDocument();
  }, 20_000);
});
