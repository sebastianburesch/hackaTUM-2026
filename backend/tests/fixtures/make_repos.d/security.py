"""BE-18 fixture repo ``security-leaks``: a token committed and removed again (history-only secret), a committed
PKCS#12 keystore, a root Dockerfile, insecure Python patterns and a vulnerable, imported PyYAML pin.

The token is assembled at import time so this source file never contains the literal pattern; it is fake (random
characters, no valid checksum) and only exists to prove that it never reaches an artefact in plaintext."""

from tests.fixtures.repo_spec import Author, Commit, RepoSpec, Special

FIXTURE_SECRET = "ghp_" + "R7tQ2mZx9KpL4vW8nB3cY6dF1gH5jS0aE2uI"
"""Plaintext of the fixture secret (tests assert it never appears in any artefact)."""

AUTHOR = Author("Sam Fixture", "sam@example.com")

SPECS = (
    RepoSpec(
        name="security-leaks",
        commits=(
            Commit(
                "2024-03-01T09:00:00+00:00",
                AUTHOR,
                "feat: service with settings",
                {
                    "requirements.txt": "pyyaml==5.3\nrequests==2.31.0\n",
                    "app/__init__.py": "",
                    "app/settings.py": f'GITHUB_TOKEN = "{FIXTURE_SECRET}"\nDEBUG = True\n',
                    "app/loader.py": (
                        "import subprocess\n"
                        "import yaml\n"
                        "from yaml import load\n\n\n"
                        "def read(path):\n"
                        "    with open(path) as handle:\n"
                        "        return load(handle)\n\n\n"
                        "def run(user_input):\n"
                        "    return subprocess.call('ls ' + user_input, shell=True)\n\n\n"
                        "def parse(text):\n"
                        "    return yaml.load(text)\n"
                    ),
                    "deploy/keystore.p12": Special(
                        "bytes", data=b"0\x82\x02\x01\x02\x01\x030\x82fixture-keystore"
                    ),
                    "Dockerfile": (
                        "FROM python:3.12\n"
                        "COPY . /app\n"
                        "RUN pip install -r /app/requirements.txt\n"
                        'CMD ["python", "-m", "app"]\n'
                    ),
                },
            ),
            Commit(
                "2024-04-01T09:00:00+00:00",
                AUTHOR,
                "fix: read the token from the environment",
                {
                    "app/settings.py": 'import os\n\nGITHUB_TOKEN = os.environ.get("GITHUB_TOKEN", "")\nDEBUG = False\n'
                },
            ),
        ),
    ),
)
