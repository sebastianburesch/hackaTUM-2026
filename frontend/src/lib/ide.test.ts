import { describe, expect, it } from "vitest";

import { clonePath, ideUrl, projectPaths, readIdeSettings, writeProjectPaths } from "./ide";

describe("ide links", () => {
  it("builds vscode, cursor and idea deep links from the configured clone path", () => {
    expect(ideUrl("vscode", "C:\\code\\shop\\", "src/A.java", 12)).toBe("vscode://file/C:/code/shop/src/A.java:12:1");
    expect(ideUrl("cursor", "/home/me/shop", "src/A B.java", 3)).toBe("cursor://file/home/me/shop/src/A%20B.java:3:1");
    expect(ideUrl("idea", "/home/me/shop", "src/A.java", 3)).toBe("idea://open?file=%2Fhome%2Fme%2Fshop%2Fsrc%2FA.java&line=3");
    expect(clonePath({ paths: { "layered-java": "/x" } }, "", ["layered-java"])).toBe("/x");
    expect(clonePath({ paths: {} }, "backend", ["backend", "frontend"])).toBeNull();
  });

  it("keeps the code folders apart per project and falls back to the legacy paths", () => {
    localStorage.clear();
    writeProjectPaths("p1", { backend: "/code/shop-backend", frontend: " " });
    writeProjectPaths("p2", { backend: "C:\\work\\pets-backend" });
    const settings = readIdeSettings();
    expect(clonePath(settings, "backend", ["backend"], "p1")).toBe("/code/shop-backend");
    expect(clonePath(settings, "backend", ["backend"], "p2")).toBe("C:\\work\\pets-backend");
    expect(projectPaths(settings, "p1", ["backend", "frontend"])).toEqual({ backend: "/code/shop-backend" });
    expect(clonePath({ paths: { backend: "/legacy" }, projects: {} }, "backend", ["backend"], "p3")).toBe("/legacy");
    localStorage.clear();
  });
});
