/** Parity with the backend (Abschnitt 13.8): the vectors are produced by `app.domain.canonical.round_half_up`
 * (regenerate: see frontend/src/test/README.md). Front- and backend must show identical numbers. */
import vectors from "../test/rounding-vectors.json";
import { roundHalfUp } from "./rounding";

describe("roundHalfUp", () => {
  it.each(vectors.cases.map((c) => [c.value, c.digits, c.expected] as const))("round(%s, %s) = %s", (value, digits, expected) => {
    expect(roundHalfUp(value, digits)).toBe(expected);
  });

  it("rounds halves away from zero", () => {
    expect(roundHalfUp(2.5, 0)).toBe(3);
    expect(roundHalfUp(-2.5, 0)).toBe(-3);
    expect(roundHalfUp(1.005, 2)).toBe(1.01);
  });
});
