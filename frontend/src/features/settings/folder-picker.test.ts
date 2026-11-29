/** Folder picker helpers: path joining, parent detection and the Git remote check. */
import { isAbsolute, joinPath, originUrl, parentOf, repoSlug } from "./folder-picker";

describe("folder picker helpers", () => {
  it("joins with the separator of the parent folder", () => {
    expect(joinPath("C:\\code\\", "shop")).toBe("C:\\code\\shop");
    expect(joinPath("/home/me/code", "shop")).toBe("/home/me/code/shop");
    expect(joinPath("", "shop")).toBe("shop");
  });

  it("knows absolute paths and their parents", () => {
    expect(isAbsolute("C:\\code\\shop")).toBe(true);
    expect(isAbsolute("shop")).toBe(false);
    expect(parentOf("C:\\code\\shop")).toBe("C:\\code");
    expect(parentOf("/home/me/shop/")).toBe("/home/me");
    expect(parentOf("shop")).toBeNull();
  });

  it("reads the origin remote and compares repositories", () => {
    const config = '[core]\n\tbare = false\n[remote "upstream"]\n\turl = https://github.com/a/b.git\n[remote "origin"]\n\turl = git@github.com:Spring-Projects/spring-petclinic.git\n';
    expect(originUrl(config)).toBe("git@github.com:Spring-Projects/spring-petclinic.git");
    expect(repoSlug(originUrl(config))).toBe("spring-projects/spring-petclinic");
    expect(repoSlug("https://github.com/spring-projects/spring-petclinic")).toBe("spring-projects/spring-petclinic");
  });
});
