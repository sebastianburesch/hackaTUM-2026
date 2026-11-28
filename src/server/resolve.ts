import { posix } from "node:path";
import type { ParsedFile } from "./parse";

const scriptExtensions = [".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs"];

export type ResolutionMethod = "jvmSymbol" | "pythonModule" | "relativeScript" | "workspaceAlias" | "rootTsconfigPath";
export type Resolution =
  | { status: "resolved"; target: ParsedFile; method: ResolutionMethod }
  | { status: "unresolvedLocal" | "unresolvedAsset" | "ambiguous" | "externalOrUnknown"; target?: undefined };

const resolved = (target: ParsedFile, method: ResolutionMethod): Resolution => ({ status: "resolved", target, method });

function localResult(specifier: string): Resolution {
  const extension = posix.extname(specifier.split(/[?#]/, 1)[0]!);
  return { status: extension && !scriptExtensions.includes(extension) && /\.(?:css|scss|sass|less|html|json|svg|png|webp|md|wasm|txt)$/i.test(extension)
    ? "unresolvedAsset" : "unresolvedLocal" };
}

function scriptTarget(base: string, files: Map<string, ParsedFile>) {
  if (scriptExtensions.includes(posix.extname(base)) && files.has(base)) return files.get(base);
  const stem = base.replace(/\.[cm]?jsx?$/, "");
  for (const extension of scriptExtensions) {
    const file = files.get(stem + extension) ?? files.get(`${base}/index${extension}`)
      ?? files.get(`${base}/public_api${extension}`);
    if (file) return file;
  }
}

export function rootScriptPaths(config: unknown) {
  if (typeof config !== "object" || config === null || !("compilerOptions" in config)) return [];
  const options = config.compilerOptions;
  if (typeof options !== "object" || options === null || !("paths" in options)
    || typeof options.paths !== "object" || options.paths === null || Array.isArray(options.paths)) return [];
  const base = "baseUrl" in options && typeof options.baseUrl === "string" ? options.baseUrl : ".";
  return Object.entries(options.paths).flatMap(([pattern, values]) => {
    const [prefix, suffix, extra] = pattern.split("*");
    if (extra !== undefined || !Array.isArray(values)) return [];
    const targets = values.filter((value): value is string => typeof value === "string" && value.split("*").length <= 2)
      .map((target) => posix.join(base, target));
    return [{ prefix: prefix!, suffix, targets }];
  }).sort((a, b) => Number(a.suffix !== undefined) - Number(b.suffix !== undefined) || b.prefix.length - a.prefix.length);
}

export function resolver(files: Map<string, ParsedFile>, aliases: Map<string, string>, configuredPaths: ReturnType<typeof rootScriptPaths>) {
  const symbols = new Map<string, { file: ParsedFile; test: boolean; ambiguous: boolean }>();
  const packages = new Set<string>();
  for (const file of files.values()) {
    const test = isTest(file.path);
    for (const symbol of file.symbols) {
      packages.add(symbol.slice(0, symbol.lastIndexOf(".")));
      const existing = symbols.get(symbol);
      if (!existing || (existing.test && !test)) {
        symbols.set(symbol, { file, test, ambiguous: false });
      } else if (existing.test === test && existing.file.path !== file.path) {
        existing.ambiguous = true;
      }
    }
  }

  return (file: ParsedFile, specifier: string, fallbackSpecifier?: string): Resolution => {
    if (file.language === "Java" || file.language === "Kotlin") {
      let symbol = specifier;
      let knownPackage = false;
      while (symbol.includes(".")) {
        const target = symbols.get(symbol);
        if (target) return target.ambiguous ? { status: "ambiguous" } : resolved(target.file, "jvmSymbol");
        symbol = symbol.slice(0, symbol.lastIndexOf("."));
        if (packages.has(symbol)) knownPackage = true;
      }
      return { status: knownPackage ? "unresolvedLocal" : "externalOrUnknown" };
    }
    if (file.language === "Python") {
      function pythonTarget(name: string) {
        const prefix = name.match(/^\.+/)?.[0] ?? "";
        const dir = prefix ? posix.join(posix.dirname(file.path), "../".repeat(prefix.length - 1)) : "";
        const base = posix.join(dir, name.slice(prefix.length).replaceAll(".", "/"));
        return files.get(`${base}.py`) ?? files.get(posix.join(base, "__init__.py"))
          ?? (!prefix ? files.get(`src/${base}.py`) ?? files.get(`src/${base}/__init__.py`) : undefined);
      }
      const target = pythonTarget(specifier) ?? (fallbackSpecifier ? pythonTarget(fallbackSpecifier) : undefined);
      return target ? resolved(target, "pythonModule") : { status: specifier.startsWith(".") ? "unresolvedLocal" : "externalOrUnknown" };
    }
    if (specifier.startsWith(".")) {
      const target = scriptTarget(posix.join(posix.dirname(file.path), specifier), files);
      return target ? resolved(target, "relativeScript") : localResult(specifier);
    }
    const configured = configuredPaths.find(({ prefix, suffix }) => suffix === undefined ? specifier === prefix
      : specifier.length >= prefix.length + suffix.length && specifier.startsWith(prefix) && specifier.endsWith(suffix));
    if (configured) {
      const matched = specifier.slice(configured.prefix.length, specifier.length - (configured.suffix?.length ?? 0));
      for (const pattern of configured.targets) {
        const target = scriptTarget(posix.normalize(pattern.replace("*", () => matched)), files);
        if (target) return resolved(target, "rootTsconfigPath");
      }
    }
    const parts = specifier.split("/");
    const segments = specifier.startsWith("@") ? 2 : 1;
    const pkg = parts.slice(0, segments).join("/");
    const root = aliases.get(pkg);
    const target = root ? scriptTarget(posix.join(root, ...parts.slice(segments)), files) : undefined;
    if (target) return resolved(target, "workspaceAlias");
    return root || configured ? localResult(specifier) : { status: "externalOrUnknown" };
  };
}

export function isTest(path: string) {
  return /(?:^|\/)(?:test|tests|__tests__|testFixtures|test-fixtures|integration-tests|e2e)(?:\/|$)|(?:[.-](?:spec|test|e2e)\.[cm]?[jt]sx?$)|(?:^|\/)(?:test_.*|.*_test)\.py$/.test(path);
}
