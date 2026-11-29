import assert from "node:assert/strict";
import { test } from "node:test";

import { atLeast, byPath, codeLensTitle } from "../src/model";
import { parseOffline } from "../src/offline";
import { findByText, parseHunks, remapLine, remapRange } from "../src/remap";
import { normalizeRemote, sameRepo } from "../src/repoUrl";

test("findings stay on the right line after the code moved by +5 / −5 lines (Abnahme EX-04)", () => {
  // Five lines inserted after line 2, finding at line 4 of the analysed commit → line 9.
  const inserted = parseHunks("diff --git a/A.java b/A.java\n@@ -2,0 +3,5 @@\n+a\n+b\n+c\n+d\n+e\n");
  assert.equal(remapLine(4, inserted), 9);
  assert.equal(remapLine(2, inserted), 2);
  // Five lines removed (3–7), finding at line 10 → line 5; a finding inside the removed block is stale.
  const removed = parseHunks("@@ -3,5 +2,0 @@\n-a\n-b\n-c\n-d\n-e\n");
  assert.equal(remapLine(10, removed), 5);
  assert.equal(remapLine(4, removed), null);
  // A changed line itself cannot be mapped; a range only needs both ends to survive.
  const changed = parseHunks("@@ -13 +13 @@\n-x\n+y\n");
  assert.equal(remapLine(13, changed), null);
  assert.deepEqual(remapRange(12, 14, changed), { start: 12, end: 14 });
  assert.equal(remapRange(13, 14, changed), null);
});

test("text fallback finds the moved line nearest to the original position", () => {
  const lines = ["a", "b", "  import x.Y;", "c", "d", "  import x.Y;"];
  assert.equal(findByText(lines, "import x.Y;", 5), 6);
  assert.equal(findByText(lines, "import z;", 3), null);
});

test("remote URLs are normalised", () => {
  assert.equal(normalizeRemote("git@github.com:LS1intum/Artemis.git"), "https://github.com/LS1intum/Artemis");
  assert.equal(normalizeRemote("https://user@GitHub.com/a/b.git/"), "https://github.com/a/b");
  assert.equal(normalizeRemote("ssh://git@gitlab.com/group/sub/repo.git"), "https://gitlab.com/group/sub/repo");
  assert.ok(sameRepo("git@github.com:a/B.git", "https://github.com/a/b"));
  assert.equal(normalizeRemote("not a url"), null);
});

test("offline findings.json and SARIF are read; grouping and lens titles", () => {
  const page = JSON.stringify({
    items: [{ fingerprint: "f1", ruleId: "ARCH-001", title: "Zyklus", severity: "high", effort: "M", facts: [{ label: "Zyklus über 2 Module" }], primarySpan: { path: "src/A.java", startLine: 4, endLine: 4 } }],
    ranks: [3],
  });
  const [f] = parseOffline(page);
  assert.equal(f?.rank, 3);
  assert.equal(codeLensTitle(f!), "RepoMonitor · #3 · Zyklus · Zyklus über 2 Module · effort M");
  const sarif = JSON.stringify({ runs: [{ results: [{ ruleId: "SEC-001", level: "error", message: { text: "CVE" }, locations: [{ physicalLocation: { artifactLocation: { uri: "pom.xml" }, region: { startLine: 9 } } }] }] }] });
  const [s] = parseOffline(sarif);
  assert.equal(s?.severity, "high");
  assert.equal(byPath([f!, s!]).get("pom.xml")?.[0]?.span.startLine, 9);
  assert.ok(atLeast("high", "medium"));
  assert.ok(!atLeast("low", "medium"));
});
