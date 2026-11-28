import { expect, test } from "bun:test";
import { parseSource } from "../src/server/parse";

test("ast-grep finds real import sites and excludes wildcard JVM imports", () => {
  const java = parseSource("src/A.java", [
    "package example;", "import static example.B.MEMBER;", "import example.pkg.*;",
    "// import fake.A;", "class A {}",
  ].join("\n"));
  expect(java.imports).toEqual([{ specifier: "example.B.MEMBER", kind: "staticMember", line: 2, end: 2 }]);
  expect(java.codeLines).toBe(4);

  const ts = parseSource("apps/example/a.ts", [
    "// import './fake';", "const doc = \"import './fake';\";",
    "export { B } from './b';", "const c = import('./c');",
  ].join("\n"));
  expect(ts.imports.map(({ specifier, line }) => [specifier, line])).toEqual([["./b", 3], ["./c", 4]]);
});
