import { describe, expect, it } from "vitest";

import { clonePath, ideUrl } from "./ide-links";

describe("ide links", () => {
  it("builds vscode, cursor and idea deep links from the configured clone path", () => {
    expect(ideUrl("vscode", "C:\\code\\shop\\", "src/A.java", 12)).toBe("vscode://file/C:/code/shop/src/A.java:12:1");
    expect(ideUrl("cursor", "/home/me/shop", "src/A B.java", 3)).toBe("cursor://file/home/me/shop/src/A%20B.java:3:1");
    expect(ideUrl("idea", "/home/me/shop", "src/A.java", 3)).toBe("idea://open?file=%2Fhome%2Fme%2Fshop%2Fsrc%2FA.java&line=3");
    expect(clonePath({ paths: { "layered-java": "/x" } }, "", ["layered-java"])).toBe("/x");
    expect(clonePath({ paths: {} }, "backend", ["backend", "frontend"])).toBeNull();
  });
});
