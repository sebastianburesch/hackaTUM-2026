# CodeAtlas

CodeAtlas measures repository dependencies with ast-grep and prepares source-backed candidates for LLM ranking. The Bun and React dashboard reads the same versioned JSON packets that the CLI exports.

## Run locally

```sh
bun install --frozen-lockfile
bun run dev
```

Open http://127.0.0.1:3000. The three included packets cover four pinned revisions each and work offline after dependencies are installed.

Choose a repository, then filter candidates by type or search module names and cited paths. Open a candidate to compare measurements over time and inspect its exact import lines. **Export ranking JSON** downloads the full packet with candidate IDs, measurements, source links, and model-ranking guidance.

## Included analyses

| Repository | Current source lines | Current commit | Pre-March-2025 commit |
| --- | ---: | --- | --- |
| [Artemis](https://github.com/ls1intum/Artemis) | 1,368,093 | `d8fc451` | `93eba08` |
| [Spring Framework](https://github.com/spring-projects/spring-framework) | 891,615 | `c6383ca` | `788b66f` |
| [Angular](https://github.com/angular/angular) | 974,717 | `63fa515` | `51b8ff2` |

The current revisions are pinned to November 2026. Each repository also includes the last commits returned by GitHub before March 1, 2025, September 1, 2025, and May 1, 2026 UTC. Full SHAs and dates are in [scripts/repos.json](scripts/repos.json). Source excerpts retain their upstream licensing. [Artemis license](https://github.com/ls1intum/Artemis/blob/d8fc4519563de28366e80edd77d2020a2c7a5157/LICENSE), [Spring Framework license](https://github.com/spring-projects/spring-framework/blob/c6383ca4d9109d72cc38e0cba61375e6647f666e/LICENSE), [Angular license](https://github.com/angular/angular/blob/63fa515ec74cb3690c2c48587d627c0c3120d0f0/LICENSE)

## Generate ranking inputs

```sh
bun run refresh
bun run refresh artemis
bun run analyze ./checkout owner/repository <40-character-sha> my-repo
bun run analyze ./checkout owner/repository <current-sha> my-repo ./older-checkout <baseline-sha>
```

Refresh caches pinned source archives in `.data/repos/` and atomically writes each analysis to `ranking-inputs/<report-id>.json`. Supply the commit SHA that matches each local checkout so source links resolve to the analyzed lines. Set `RANKING_INPUT_DIR` to use a different input directory in the analysis commands, ranking CLI, or server.

## Export a model-sized view

```sh
bun run ranking:input artemis > screen.json
bun run ranking:input artemis --select module:account module:assessment > shortlist.json
bun run ranking:input artemis --batch 1 48000 > batch-1.json
```

The screening view helps an LLM shortlist candidate IDs. The selection view expands those IDs with their full measurements and citations. The batch view walks the full inventory in candidate-ID order, keeps each candidate with its evidence, and defaults to 48,000 UTF-8 bytes per batch. Each batch reports the total batch count.

## What the analyzer measures

- **Cycles** include component size and density, external reach, source-backed return paths, reciprocal boundary examples, and the graph effect of removing one of the six thinnest tested boundaries.
- **Module coupling** includes direct and transitive fan-in and fan-out, shares by file and import site, and the most widely imported files. Modules qualify with at least two incoming or three outgoing boundaries.
- **Growing boundaries** include import counts, distinct source and target files, ratios normalized by importer size, and historical observations. A boundary qualifies at eight current sites and growth of at least five sites and 25% against an earlier snapshot where both modules appeared.
- **Evidence and coverage** include commit-pinned line links, bounded excerpts, import forms, resolution methods, and counts of parser errors, skipped source files, and unresolved references. ast-grep measures Java, Kotlin, TypeScript, JavaScript, and Python.

The product-source projection keeps source-to-source imports and filters type-only forms. The broad graph also captures tooling, examples, and type-only imports under conventional test exclusions. Module and source-role boundaries follow file paths. Use commit history or build configuration to validate interpretations about execution, rename continuity, or AI involvement.

## Verify and run in production

```sh
bun run check
bun test
bun run build
(cd dist && RANKING_INPUT_DIR=../ranking-inputs NODE_ENV=production bun index.js)
```

Use `bun run start` for production mode from the repository root. Set `PORT` to use a different port.
