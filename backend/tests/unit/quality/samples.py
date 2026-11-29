"""Sample checkout for the BE-16 lint adapters. The recorded tool outputs under ``recordings/`` were produced by
running the pinned tools (versions in the directory names) on exactly these files with the baseline configurations
from ``rules/lint/``; absolute paths were replaced by ``/workspace/checkout``."""

import hashlib
from pathlib import Path

from app.domain.models.inventory import FileClass, FileInventory, InventoryFile

LINT_SAMPLE: dict[str, str] = {
    ".editorconfig": "root = true\n\n[*]\nindent_style = space\nindent_size = 4\ninsert_final_newline = true\n"
    "trim_trailing_whitespace = true\n",
    "Dockerfile": "FROM ubuntu:latest\nRUN apt-get update && apt-get install -y curl\nADD app.tar.gz /app\n",
    "scripts/deploy.sh": "#!/bin/sh\ncd $1\nrm -rf $TARGET/*\necho `date`\n",
    "src/app/tabs.py": "def g():\n\treturn 1   \n",
    "src/app/util.py": "import os\nimport sys\n\n\ndef helper(x):\n    try:\n        return x / 0\n    except:\n"
    "        return None\n\n\ndef unused_args(a, b):\n    l = 1\n    return a\n",
    "src/main/java/app/Service.java": "package app;\n\nimport java.util.List;\n\npublic class Service {\n"
    '    public void run() {\n        try {\n            System.out.println("x");\n        } catch (Exception e) {\n'
    "        }\n    }\n}\n",
    "web/src/main.ts": 'var x: any = 1;\nif (x == 2) { console.log("debug"); }\n'
    "export function f(a: number) { debugger; return a; }\n",
}

_CLASSES = {".editorconfig": FileClass.CONFIG, "Dockerfile": FileClass.CONFIG}
_LANGUAGES = {".py": "python", ".java": "java", ".ts": "typescript", ".sh": "shell"}


def write_sample(root: Path) -> FileInventory:
    files = []
    for path, text in sorted(LINT_SAMPLE.items()):
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        data = text.encode()
        suffix = "." + path.rsplit(".", 1)[-1] if "." in path.rsplit("/", 1)[-1] else ""
        files.append(
            InventoryFile(
                path=path,
                blob=hashlib.sha1(data).hexdigest(),
                size=len(data),
                file_class=_CLASSES.get(path, FileClass.SOURCE),
                language=_LANGUAGES.get(suffix),
            )
        )
    return FileInventory(files=tuple(files))
