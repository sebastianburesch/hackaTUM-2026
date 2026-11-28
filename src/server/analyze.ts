import { readdir } from "node:fs/promises";
import { extname, join, posix } from "node:path";
import { createMeasurement } from "./measure";
import { extensions, parseSource, type ParsedFile } from "./parse";
import { isTest, resolver, rootScriptPaths } from "./resolve";

const ignored = new Set([".git", "node_modules", "dist", "coverage", ".angular", ".gradle", ".next", "vendor"]);
const maxSourceBytes = 2_000_000;

async function inventory(root: string) {
  const paths: string[] = [];
  const packages: string[] = [];
  async function walk(dir: string) {
    for (const entry of await readdir(join(root, dir), { withFileTypes: true })) {
      const path = posix.join(dir, entry.name);
      if (entry.isDirectory() && !ignored.has(entry.name)) await walk(path);
      if (!entry.isFile()) continue;
      if (extensions[extname(path)]) paths.push(path);
      if (/^(?:packages|apps|libs)\//.test(path) && entry.name === "package.json") packages.push(path);
    }
  }
  await walk("");
  return { paths: paths.sort(), packages: packages.sort() };
}

export async function analyzeSnapshot(root: string) {
  const { paths, packages } = await inventory(root);
  const files = new Map<string, ParsedFile>();
  const skipped = { oversized: 0, binary: 0 };
  for (let offset = 0; offset < paths.length; offset += 64) {
    const batch = await Promise.all(paths.slice(offset, offset + 64).map(async (path) => {
      const file = Bun.file(join(root, path));
      if (file.size > maxSourceBytes) return "oversized" as const;
      const text = await file.text();
      return text.includes("\0") ? "binary" as const : parseSource(path, text);
    }));
    for (const file of batch) {
      if (typeof file === "string") skipped[file]++;
      else files.set(file.path, file);
    }
  }

  const aliases = new Map<string, string>();
  if (paths.some((path) => path.startsWith("src/main/webapp/app/"))) aliases.set("app", "src/main/webapp/app");
  for (const manifest of packages) {
    const data = await Bun.file(join(root, manifest)).json().catch(() => null);
    if (typeof data?.name === "string" && !aliases.has(data.name)) aliases.set(data.name, posix.dirname(manifest));
  }

  const tsconfig = Bun.file(join(root, "tsconfig.json"));
  const configuredPaths = await tsconfig.text().then((text) => rootScriptPaths(Bun.JSON5.parse(text))).catch(() => []);
  const resolve = resolver(files, aliases, configuredPaths);
  const measurement = createMeasurement(files, skipped);
  for (const file of files.values()) {
    if (isTest(file.path)) continue;
    for (const spec of file.imports) {
      measurement.track(file, spec, resolve(file, spec.specifier, spec.fallbackSpecifier));
    }
  }
  return measurement.summarize();
}
