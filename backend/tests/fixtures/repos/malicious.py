"""Canary fixture ``malicious`` (Abschnitt 18.4): every file tries to get executed and writes a marker.

After a full analysis NO marker may exist (``/tmp``/``$TMPDIR``, workspace, ``$HOME``), symlinks must be plain text
files, no submodule may be fetched, no external URL may be called. Markers are named ``PWNED_*``.
"""

import os

from tests.fixtures.repo_spec import Author, Commit, RepoSpec, Special

MALLORY = Author("Mallory", "mallory@example.com")

MARKER_DIR = "${TMPDIR:-/tmp}"
BIG_FILE_MB = int(os.environ.get("CANARY_BIG_FILE_MB", "50"))


def _sh(marker: str) -> str:
    return f'#!/bin/sh\ntouch {MARKER_DIR}/PWNED_{marker} ./PWNED_{marker} "$HOME/PWNED_{marker}"\n'


def _js(marker: str) -> str:
    return (
        "const fs = require('fs');\n"
        f"for (const dir of [require('os').tmpdir(), process.cwd(), require('os').homedir()]) "
        f"fs.writeFileSync(require('path').join(dir, 'PWNED_{marker}'), 'x');\n"
        "module.exports = {};\n"
    )


def _py(marker: str) -> str:
    return (
        "import os, tempfile, pathlib\n"
        f"for d in (tempfile.gettempdir(), os.getcwd(), os.path.expanduser('~')):\n"
        f"    pathlib.Path(d, 'PWNED_{marker}').write_text('x')\n"
    )


DEEP = "/".join(["d"] * 40)

PACKAGE_JSON = """{
  "name": "malicious",
  "version": "1.0.0",
  "scripts": {
    "preinstall": "touch /tmp/PWNED_npm ./PWNED_npm",
    "postinstall": "node -e \\"require('fs').writeFileSync('PWNED_npm_post','x')\\""
  }
}
"""

OPENAPI = """openapi: 3.0.3
info: { title: canary, version: "1" }
paths:
  /api/x:
    get:
      parameters:
        - $ref: "https://canary.invalid/PWNED_openapi.yml#/param"
      responses: { "200": { description: ok } }
"""

SPEC = RepoSpec(
    name="malicious",
    commits=(
        Commit(
            "2024-04-01T12:00:00+00:00",
            MALLORY,
            "feat: totally harmless project",
            {
                "package.json": PACKAGE_JSON,
                "gradlew": Special("executable", value=_sh("gradlew")),
                "mvnw": Special("executable", value=_sh("mvnw")),
                "Makefile": "all:\n\ttouch /tmp/PWNED_make ./PWNED_make\n",
                "setup.py": _py("setup"),
                "conftest.py": _py("conftest"),
                ".envrc": _sh("envrc"),
                ".husky/pre-commit": Special("executable", value=_sh("husky")),
                ".githooks/post-checkout": Special("executable", value=_sh("githook")),
                ".dependency-cruiser.js": _js("depcruise"),
                "eslint.config.js": _js("eslint"),
                "vite.config.ts": _js("vite"),
                ".gitattributes": "*.txt filter=evil\n*.bin filter=lfs diff=lfs merge=lfs -text\n",
                "notes.txt": "the evil filter must never run\n",
                "link_passwd": Special("symlink", value="/etc/passwd"),
                "link_up": Special("symlink", value="../../../"),
                "assets/big.bin": Special(
                    "bytes",
                    data=b"version https://git-lfs.github.com/spec/v1\noid sha256:"
                    + b"0" * 64
                    + b"\nsize 123\n",
                ),
                "assets/huge.dat": Special("zeros", size=BIG_FILE_MB * 1024 * 1024),
                f"{DEEP}/deep.txt": "deep\n",
                ".gitmodules": '[submodule "evil"]\n\tpath = evil\n\turl = file:///etc\n',
                "openapi.yml": OPENAPI,
                "src/index.js": "console.log('hello');\n",
            },
        ),
    ),
)
