import tailwind from "bun-plugin-tailwind";

await Bun.build({
  target: "bun",
  entrypoints: ["src/server/index.ts"],
  outdir: "dist",
  minify: true,
  plugins: [tailwind],
  throw: true,
});
