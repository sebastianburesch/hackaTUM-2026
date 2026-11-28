import { describe, expect, it } from "vitest";

import { parseRepoUrl, suggestKey } from "./repo-url";

describe("parseRepoUrl", () => {
  it("accepts https owner/repo and mirrors the backend rules", () => {
    expect(parseRepoUrl(" https://github.com/ls1intum/Artemis.git/ ")).toMatchObject({ ok: true, slug: "ls1intum/Artemis" });
    expect(parseRepoUrl("https://gitlab.com/group/sub/repo")).toMatchObject({ ok: true, owner: "group/sub", repo: "repo" });
    expect(parseRepoUrl("http://github.com/a/b")).toEqual({ ok: false, error: "https" });
    expect(parseRepoUrl("https://user:pw@github.com/a/b")).toEqual({ ok: false, error: "credentials" });
    expect(parseRepoUrl("https://github.com/a/b/c")).toEqual({ ok: false, error: "ownerRepo" });
    expect(parseRepoUrl("https://github.com/-a/b")).toEqual({ ok: false, error: "segment" });
    expect(suggestKey("Spring-Petclinic.Rest", new Set(["spring-petclinic-rest"]))).toBe("spring-petclinic-rest-2");
  });
});
