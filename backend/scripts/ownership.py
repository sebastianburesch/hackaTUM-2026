"""File ownership (Abschnitt 6, 20): generate ``docs/ownership.yaml`` from the module registry and check that a
module branch ``mod/<id>`` only touches files its module owns.

    uv run python -m scripts.ownership               # write docs/ownership.yaml
    uv run python -m scripts.ownership --check       # fail if docs/ownership.yaml is stale
    uv run python -m scripts.ownership --branch mod/be-14 --base origin/main   # CI "Dateibesitz"-Check

Shared files (``backend/pipeline.yaml`` – one pre-created block per step – and ``docs/integration-log.md``) are
open to every module; anything else outside the module's globs needs a CCR (docs/contracts/).
"""

import fnmatch
import subprocess
import sys
from pathlib import Path

import yaml

from app.contracts.modules import CATALOG_FILE_OF_MODULE, MODULES

REPO = Path(__file__).resolve().parents[2]
TARGET = REPO / "docs" / "ownership.yaml"
SHARED = ["backend/pipeline.yaml", "docs/integration-log.md"]

FRONTEND_FEATURES: dict[str, list[str]] = {
    "fe-01": ["projects", "run"],
    "fe-02": ["overview", "tour"],
    "fe-03": ["architecture"],
    "fe-04": ["hotspots"],
    "fe-05": ["quality"],
    "fe-06": ["security"],
    "fe-07": ["team"],
    "fe-08": ["timeline"],
    "fe-09": ["plan", "simulator"],
    "fe-10": ["compare"],
    "fe-11": ["methodology", "admin"],
    "fe-12": ["finding-drawer", "entity-drawer", "ide"],
    "fe-13": ["search"],
    "fe-14": ["dataflow", "impact"],
    "fe-15": ["system"],
    "fe-16": ["sql"],
}

# Paths outside a module's package that Abschnitt 6 assigns to it.
EXTRA: dict[str, list[str]] = {
    "be-01": [
        "backend/rules/filters/vendor.yaml",
        "backend/rules/filters/generated.yaml",
        "backend/rules/filters/bots.yaml",
    ],
    "be-08": ["backend/app/adapters/datasources/registry_*.py"],
    "be-10": ["backend/rules/architecture/**"],
    "be-12": ["backend/rules/concerns/**"],
    "be-16": ["backend/rules/lint/**", "backend/rules/curated/**"],
    "be-17": ["backend/rules/filters/tests.yaml", "backend/app/adapters/datasources/codecov.py"],
    "be-18": [
        "backend/rules/security/**",
        "backend/app/adapters/datasources/osv.py",
        "backend/app/adapters/datasources/epss.py",
        "backend/app/adapters/datasources/kev.py",
    ],
    "be-21": [
        "backend/app/domain/grading/**",
        "backend/rules/grading/model.yaml",
        "backend/rules/grading/model_partition.yaml",
        "backend/rules/grading/effort.yaml",
        "backend/rules/grading/noise.yaml",
    ],
    "be-22": ["backend/app/domain/simulation/**"],
    "be-23": ["backend/app/adapters/llm/**", "backend/app/worker/handlers/judge_finding.py"],
    "be-26": ["backend/rules/filters/ai_markers.yaml", "backend/app/worker/handlers/compare.py"],
    "ex-01": ["backend/app/worker/handlers/export_pptx.py", "backend/tests/unit/pptx/**"],
    "ex-02": [
        "backend/app/worker/handlers/export_sarif.py",
        "backend/tests/unit/sarif/**",
        "backend/tests/fixtures/sarif-2.1.0.schema.json",
    ],
    "ex-03": ["backend/app/worker/handlers/export_report.py", "backend/tests/unit/report/**"],
    "ex-04": ["vscode-extension/**"],
    "ops-01": ["tools/benchmark/**", "benchmark/**"],
}


def _package_globs(package: str) -> tuple[list[str], str]:
    """Globs for a module package and its short name (used for rules/templates/tests folders)."""
    parts = package.split(".")
    short = parts[-1]
    return [f"backend/{'/'.join(parts)}/**"], short


def build() -> dict[str, list[str]]:
    owners: dict[str, list[str]] = {}
    for module in MODULES:
        if module.kind == "backbone":
            continue
        globs: list[str] = []
        if module.package:
            package_globs, short = _package_globs(module.package)
            globs += package_globs
            if module.kind == "backend":
                rule_file = CATALOG_FILE_OF_MODULE.get(module.id, f"{short}.yaml")
                globs += [
                    f"backend/rules/catalog/{rule_file}",
                    f"backend/rules/metrics/{rule_file}",
                    f"backend/rules/grading/{rule_file}",
                    f"backend/rules/templates/{short}/**",
                    f"backend/tests/unit/{short}/**",
                    f"backend/tests/integration/{short}/**",
                    f"backend/tests/fixtures/expected/{short}/**",
                    f"backend/tests/fixtures/make_repos.d/{short}.py",
                ]
            globs += [
                f"backend/tools/{module.id}.dockerfile-fragment",
                f"backend/rules/literature.d/{module.id}.yaml",
            ]
        for feature in FRONTEND_FEATURES.get(module.id, []):
            globs += [
                f"frontend/src/features/{feature}/**",
                f"frontend/src/locales/*/{feature}.json",
                f"frontend/src/mocks/fixtures/{feature}/**",
                f"frontend/e2e/{feature}/**",
            ]
        globs += EXTRA.get(module.id, [])
        globs.append(f"docs/modules/{module.id}.md")
        owners[module.id] = sorted(set(globs))
    # An explicit assignment (EXTRA) wins over a generic one, e.g. rules/grading/model.yaml is BE-21, not BE-09.
    explicit = {glob: owner for owner, globs in EXTRA.items() for glob in globs}
    for owner, globs in owners.items():
        owners[owner] = [g for g in globs if explicit.get(g, owner) == owner]
    claimed: dict[str, str] = {}
    for owner, globs in owners.items():
        for glob in globs:
            if glob in claimed:
                raise SystemExit(f"{glob} claimed by {claimed[glob]} and {owner}")
            claimed[glob] = owner
    return owners


def render() -> str:
    header = (
        "# GENERATED by `make ownership` (backend/scripts/ownership.py) – do not edit.\n"
        "# Owner → globs (Abschnitt 6). Everything not listed belongs to the backbone [B]; changes there need a CCR.\n"
    )
    body = {"shared": SHARED, "owners": build()}
    return header + yaml.safe_dump(body, sort_keys=True, allow_unicode=True, width=120)


def _matches(path: str, globs: list[str]) -> bool:
    for pattern in globs:
        if pattern.endswith("/**"):
            if path.startswith(pattern[:-2]):
                return True
        elif fnmatch.fnmatchcase(path, pattern):
            return True
    return False


def check_branch(branch: str, base: str) -> int:
    if not branch.startswith("mod/"):
        print(f"{branch}: not a module branch – ownership check skipped")
        return 0
    module_id = branch.removeprefix("mod/").split("/")[0]
    owners = build()
    if module_id not in owners:
        print(f"unknown module id in branch name: {module_id}", file=sys.stderr)
        return 1
    command = ["git", "diff", "--name-only", f"{base}...HEAD"]  # git from PATH: CI runner
    diff = subprocess.run(command, cwd=REPO, capture_output=True, text=True, check=True)
    foreign = [p for p in diff.stdout.splitlines() if p and not _matches(p, owners[module_id] + SHARED)]
    if foreign:
        print(f"{module_id} changed files it does not own (open a CCR in docs/contracts/):", file=sys.stderr)
        for path in foreign:
            print(f"  {path}", file=sys.stderr)
        return 1
    print(f"{module_id}: all changed files are owned by the module")
    return 0


def main(argv: list[str]) -> int:
    if "--branch" in argv:
        branch = argv[argv.index("--branch") + 1]
        base = argv[argv.index("--base") + 1] if "--base" in argv else "origin/main"
        return check_branch(branch, base)
    content = render()
    if "--check" in argv:
        current = TARGET.read_text(encoding="utf-8") if TARGET.exists() else ""
        if current != content:
            print("docs/ownership.yaml is stale – run `make ownership`", file=sys.stderr)
            return 1
        print("docs/ownership.yaml is up to date")
        return 0
    TARGET.parent.mkdir(parents=True, exist_ok=True)
    TARGET.write_text(content, encoding="utf-8", newline="\n")
    print(f"wrote {TARGET}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
