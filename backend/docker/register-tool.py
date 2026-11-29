#!/usr/bin/env python3
"""Add a tool to the TOOL_REGISTRY (/opt/tools/registry.json) at image build time (Abschnitt 19.2).

Usage: register-tool <name> <absolute-path> <version> [--version-args ARG ...] [--prefix-args ARG ...]

<name> must be a value of ``app.ports.tools.ToolName``; the worker validates every entry once at start with
``--version``. Entries are kept sorted so the file is deterministic.
"""

import json
import os
import sys
from pathlib import Path

REGISTRY = Path(os.environ.get("TOOL_REGISTRY", "/opt/tools/registry.json"))


def main(argv: list[str]) -> int:
    if len(argv) < 3:
        print(__doc__, file=sys.stderr)
        return 2
    name, path, version, *rest = argv
    if not Path(path).is_absolute():
        print(f"register-tool: path must be absolute: {path}", file=sys.stderr)
        return 2
    options: dict[str, list[str]] = {"--version-args": [], "--prefix-args": []}
    current: str | None = None
    for item in rest:
        if item in options:
            current = item
        elif current is None:
            print(f"register-tool: unexpected argument {item}", file=sys.stderr)
            return 2
        else:
            options[current].append(item)
    REGISTRY.parent.mkdir(parents=True, exist_ok=True)
    data = json.loads(REGISTRY.read_text(encoding="utf-8")) if REGISTRY.exists() else {"tools": {}}
    entry: dict[str, object] = {"path": path, "version": version}
    if options["--version-args"]:
        entry["version_args"] = options["--version-args"]
    if options["--prefix-args"]:
        entry["prefix_args"] = options["--prefix-args"]
    data["tools"][name] = entry
    data["tools"] = dict(sorted(data["tools"].items()))
    REGISTRY.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    print(f"registered {name} {version} at {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
