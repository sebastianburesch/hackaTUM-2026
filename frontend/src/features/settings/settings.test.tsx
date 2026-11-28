/** FE-11 acceptance: IDE clone paths are stored locally, AI cost comes from the server. */
import { fireEvent, screen } from "@testing-library/react";

import { IDE_STORAGE_KEY } from "../../lib/ide";
import { A, renderAt, withMockServer } from "../../mocks/render";

withMockServer();

describe("FE-11 settings", () => {
  it("stays inside the project and saves the clone path", async () => {
    renderAt(`${A}/settings`);
    expect(await screen.findByText("AI cost")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Overview/ })).toBeInTheDocument();
    fireEvent.change(screen.getAllByRole("textbox")[0] as HTMLElement, { target: { value: "/home/me/shop" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    expect(localStorage.getItem(IDE_STORAGE_KEY)).toContain("/home/me/shop");
  }, 20_000);
});
