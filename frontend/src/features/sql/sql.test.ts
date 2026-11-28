import { describe, expect, it } from "vitest";

import { EXAMPLES, toCsv } from "./queries";

describe("FE-16 SQL console helpers", () => {
  it("exports RFC 4180 CSV and ships the profile's example queries", () => {
    expect(toCsv(["node", "value"], [{ node: 'a,"b"', value: 1.5 }, { node: "c", value: null }])).toBe('node,value\r\n"a,""b""",1.5\r\nc,');
    expect(EXAMPLES.map((e) => e.id)).toEqual(["complexityChurn", "modules", "overview", "testRatioTrend"]);
    expect(EXAMPLES.every((e) => /FROM metrics/.test(e.sql))).toBe(true);
  });
});
