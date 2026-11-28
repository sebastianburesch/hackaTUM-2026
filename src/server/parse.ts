import { Lang, parse, registerDynamicLanguage, type SgNode } from "@ast-grep/napi";
import java from "@ast-grep/lang-java";
import kotlin from "@ast-grep/lang-kotlin";
import python from "@ast-grep/lang-python";
import { extname, posix } from "node:path";

registerDynamicLanguage({ java, kotlin, python });

export const extensions: Record<string, { grammar: Lang | string; label: string }> = {
  ".java": { grammar: "java", label: "Java" },
  ".kt": { grammar: "kotlin", label: "Kotlin" },
  ".kts": { grammar: "kotlin", label: "Kotlin" },
  ".py": { grammar: "python", label: "Python" },
  ".ts": { grammar: Lang.TypeScript, label: "TypeScript" },
  ".mts": { grammar: Lang.TypeScript, label: "TypeScript" },
  ".cts": { grammar: Lang.TypeScript, label: "TypeScript" },
  ".tsx": { grammar: Lang.Tsx, label: "TypeScript" },
  ".js": { grammar: Lang.JavaScript, label: "JavaScript" },
  ".mjs": { grammar: Lang.JavaScript, label: "JavaScript" },
  ".cjs": { grammar: Lang.JavaScript, label: "JavaScript" },
  ".jsx": { grammar: Lang.JavaScript, label: "JavaScript" },
};

export interface ImportRef {
  specifier: string;
  line: number;
  end: number;
  kind: ImportKind;
  fallbackSpecifier?: string;
}

export type ImportKind = "import" | "reExport" | "typeOnly" | "dynamicImport" | "require" | "staticMember";

export interface ParsedFile {
  path: string;
  grammar: string;
  language: string;
  module: string;
  codeLines: number;
  syntaxError: boolean;
  imports: ImportRef[];
  symbols: string[];
  omitted: { wildcardJvm: number; computedScript: number };
}

export function moduleFor(path: string) {
  const feature = path.match(/^src\/(?:main|test)\/java\/de\/tum\/cit\/aet\/artemis\/([^/]+)\//);
  if (feature) return feature[1]!;
  const frontend = path.match(/^src\/main\/webapp\/app\/([^/]+)\//);
  if (frontend) return `web/${frontend[1]}`;
  const parts = path.split("/");
  if ((parts[0] === "packages" || parts[0] === "libs" || parts[0] === "apps") && parts.length > 2) {
    return parts.slice(0, 2).join("/");
  }
  if (parts[0] === "src" && parts.length > 2) {
    // Distinct source roots must keep independent dependency paths.
    return parts.slice(0, parts[1] === "main" && parts.length > 3 ? 3 : 2).join("/");
  }
  return parts.length > 1 ? parts[0]! : "(root)";
}

function reference(specifier: string, node: SgNode, kind: ImportKind = "import"): ImportRef {
  const range = node.range();
  return { specifier, kind, line: range.start.line + 1, end: range.end.line + 1 };
}

function typeOnlyStatement(node: SgNode) {
  const children = node.children();
  if (children.some((child) => child.kind() === "type")) return true;
  // The TypeScript grammar may recover the type token in an export-type star as an ERROR.
  if (/^export\s+type\s+\*/.test(node.text())) return true;
  const importClause = children.find((child) => child.kind() === "import_clause")?.children().filter((child) => child.isNamed());
  const clause = children.find((child) => child.kind() === "export_clause")
    ?? (importClause?.length === 1 && importClause[0]?.kind() === "named_imports" ? importClause[0] : undefined);
  const bindings = clause?.children().filter((child) => child.kind() === "import_specifier" || child.kind() === "export_specifier");
  return Boolean(bindings?.length && bindings.every((binding) => binding.children().some((child) => child.kind() === "type")));
}

function insideType(node: SgNode) {
  for (let parent = node.parent(); parent; parent = parent.parent()) {
    const kind = String(parent.kind());
    if (kind === "type_annotation" || kind === "type_alias_declaration" || kind === "interface_declaration"
      || kind === "type_arguments" || kind === "implements_clause") return true;
    if (kind.endsWith("_statement") || kind === "arrow_function") return false;
  }
  return false;
}

export function parseSource(path: string, source: string): ParsedFile {
  const { grammar, label } = extensions[extname(path)]!;
  const root = parse(grammar, source).root();
  const imports: ImportRef[] = [];
  const symbols: string[] = [];
  const omitted = { wildcardJvm: 0, computedScript: 0 };
  const isJvm = label === "Java" || label === "Kotlin";
  const isScript = label === "TypeScript" || label === "JavaScript";
  const topLevel = root.children();
  if (isJvm) {
    const packageNode = topLevel.find((node) => ["package_declaration", "package_header"].includes(String(node.kind())));
    const pkg = packageNode?.text().match(/^package\s+([\w.$]+)/)?.[1];
    for (const node of topLevel.flatMap((node) => node.kind() === "import_list" ? node.children() : [node])) {
      if (["import_declaration", "import", "import_header"].includes(String(node.kind()))) {
        const name = node.text().match(/^import\s+(?:static\s+)?([\w$]+(?:\.[\w$]+)*(?:\.\*)?)/)?.[1];
        if (name?.endsWith(".*")) omitted.wildcardJvm++;
        else if (name) imports.push(reference(name, node, /^import\s+static\b/.test(node.text()) ? "staticMember" : "import"));
      }
      const name = node.field("name")?.text() ?? node.children().find((child) => child.kind() === "type_identifier")?.text();
      if (pkg && name && /(?:declaration|object)$/.test(String(node.kind())) && node !== packageNode) {
        symbols.push(`${pkg}.${name}`);
      }
    }
    if (pkg && !symbols.length) symbols.push(`${pkg}.${posix.basename(path, extname(path))}`);
  }

  if (isScript) {
    const ambient = /\.d\.[cm]?ts$/.test(path);
    for (const node of topLevel) {
      if (node.kind() !== "import_statement" && node.kind() !== "export_statement") continue;
      const value = node.field("source")?.text();
      const required = node.children().find((child) => child.kind() === "import_require_clause")
        ?.children().find((child) => child.kind() === "string")?.text();
      const literal = value ?? required;
      if (literal) {
        const kind = ambient || typeOnlyStatement(node) ? "typeOnly"
          : required ? "require" : node.kind() === "export_statement" ? "reExport" : "import";
        imports.push(reference(literal.slice(1, -1), node, kind));
      }
    }
    for (const node of root.findAll({ rule: { kind: "call_expression" } })) {
      const callee = node.field("function")?.text();
      if (callee !== "require" && callee !== "import") continue;
      const argument = node.field("arguments")?.children().find((child) => child.isNamed() && child.kind() !== "comment");
      if (argument?.kind() === "string"
        || (argument?.kind() === "template_string" && !argument.children().some((child) => child.kind() === "template_substitution"))) {
        const kind = ambient || (label === "TypeScript" && insideType(node)) ? "typeOnly"
          : callee === "require" ? "require" : "dynamicImport";
        imports.push(reference(argument.text().slice(1, -1), node, kind));
      } else {
        omitted.computedScript++;
      }
    }
  }

  if (label === "Python") {
    for (const node of root.findAll({ rule: { any: [{ kind: "import_statement" }, { kind: "import_from_statement" }] } })) {
      if (node.kind() === "import_from_statement") {
        const module = node.field("module_name")?.text();
        if (!module) continue;
        const names = node.fieldChildren("name");
        if (/^\.+$/.test(module) && names.length) {
          for (const item of names) {
            const name = item.field("name")?.text() ?? item.text();
            imports.push({ ...reference(module + name, node), fallbackSpecifier: module });
          }
        } else {
          imports.push(reference(module, node));
        }
      } else {
        for (const item of node.fieldChildren("name")) {
          imports.push(reference(item.field("name")?.text() ?? item.text(), node));
        }
      }
    }
  }

  const lines = source.split("\n");
  const commentKinds = label === "Java" ? ["line_comment", "block_comment"]
    : label === "Kotlin" ? ["line_comment", "multiline_comment"] : ["comment"];
  const comments = root.findAll({ rule: { any: commentKinds.map((kind) => ({ kind })) } });
  // Tree-sitter ranges use byte columns. Only strip a line when the portions
  // outside the comment are whitespace, so inline code is still counted.
  const commentLines = new Set<number>();
  for (const comment of comments) {
    const { start, end } = comment.range();
    for (let i = start.line; i <= end.line; i++) {
      const bytes = Buffer.from(lines[i] ?? "");
      const before = i === start.line ? bytes.subarray(0, start.column).toString() : "";
      const after = i === end.line ? bytes.subarray(end.column).toString() : "";
      if (!(before + after).trim()) commentLines.add(i);
    }
  }
  return {
    path, grammar, language: label, module: moduleFor(path), symbols, imports, omitted,
    codeLines: lines.reduce((count, line, i) => count + Number(Boolean(line.trim()) && !commentLines.has(i)), 0),
    syntaxError: Boolean(root.find({ rule: { kind: "ERROR" } })),
  };
}
