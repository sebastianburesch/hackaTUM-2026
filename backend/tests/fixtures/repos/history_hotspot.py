"""Fixture repo ``history-hotspot`` (Abschnitt 18.1) – history-heavy, generated programmatically but fully
deterministic.

Built-in properties:
- hotspot ``src/core/engine.py``: changed in most commits and complex (nested branches)
- hidden coupling: ``src/core/config.py`` and ``src/ui/settings.py`` always change together, no import between them
- fix commits (``fix: …``) touching the engine in the test window (last 6 months) for SZZ / calibration
- author change: Erin owns ``src/legacy/`` and is inactive > 180 days before HEAD (knowledge loss)
- rework: lines added to ``src/core/engine.py`` and rewritten within 21 days
- one mass commit (> 100 files, added ≈ deleted), bot commits (dependabot[bot]), commits before and after
  2025-03-01, an AI trailer (``Co-authored-by: Claude``)
- [CA] module cycle ``core`` ↔ ``ui`` that gains ``legacy`` between two snapshots, and a module edge
  ``ui → core`` that grows from 4 to 9 import sites (just above the BE-26 growth threshold)
"""

from datetime import UTC, datetime, timedelta

from tests.fixtures.repo_spec import Author, Commit, RepoSpec

ERIN = Author("Erin Legacy", "erin@example.com")
FINN = Author("Finn Core", "12345+finn@users.noreply.github.com")
GINA = Author("Gina UI", "gina@example.com")
BOT = Author("dependabot[bot]", "49699333+dependabot[bot]@users.noreply.github.com")

START = datetime(2023, 6, 5, 9, 0, tzinfo=UTC)


def _engine(version: int) -> str:
    branches = "\n".join(
        f"""    if mode == "m{i}":
        for item in items:
            if item > {i}:
                total += item * {version}
            elif item < 0:
                total -= item
"""
        for i in range(3 + version % 4)
    )
    return f'''"""Core engine (version {version})."""

from src.ui import widgets


def run(mode, items):
    total = 0
{branches}    return total + widgets.WIDTH


def describe():
    return "engine v{version}"
'''


def _config(version: int) -> str:
    return f"TIMEOUT = {10 + version}\nRETRIES = {version % 5}\n"


def _settings(version: int) -> str:
    return f'LABEL_TIMEOUT = "Timeout ({10 + version}s)"\nLABEL_RETRIES = "Retries"\n'


def _widgets(import_sites: int, with_legacy: bool) -> str:
    imports = "\n".join(f"from src.core.engine import describe as describe_{i}" for i in range(import_sites))
    legacy = "from src.legacy import old\n" if with_legacy else ""
    return f"{imports}\n{legacy}\nWIDTH = 80\n"


def _legacy(with_core: bool) -> str:
    head = "from src.core import engine\n\n" if with_core else ""
    return f'{head}def old():\n    return "legacy"\n'


def _commits() -> tuple[Commit, ...]:
    commits: list[Commit] = [
        Commit(
            START.isoformat(),
            ERIN,
            "feat: initial legacy and core",
            {
                "README.md": "# History hotspot fixture\n",
                "src/__init__.py": "",
                "src/core/__init__.py": "",
                "src/core/engine.py": _engine(0),
                "src/core/config.py": _config(0),
                "src/ui/__init__.py": "",
                "src/ui/widgets.py": _widgets(4, with_legacy=False),
                "src/ui/settings.py": _settings(0),
                "src/legacy/__init__.py": "",
                "src/legacy/old.py": _legacy(with_core=False),
                "src/legacy/report.py": "def report():\n    return 'report'\n",
                "requirements.txt": "requests==2.31.0\n",
            },
        ),
    ]
    day = START
    for i in range(1, 37):  # every 21 days: 2023-06 … 2025-07 (across the 2025-03-01 cutoff)
        day = day + timedelta(days=21)
        author = ERIN if day < datetime(2024, 3, 1, tzinfo=UTC) else (FINN if i % 3 else GINA)
        changes: dict[str, str | None] = {"src/core/engine.py": _engine(i)}
        if i % 4 == 0:
            changes["src/core/config.py"] = _config(i)
            changes["src/ui/settings.py"] = _settings(i)
        if i == 12:
            changes["src/legacy/old.py"] = _legacy(with_core=True)
            changes["src/ui/widgets.py"] = _widgets(4, with_legacy=True)
        if i == 20:
            changes["src/ui/widgets.py"] = _widgets(9, with_legacy=True)
        message = (
            f"fix: engine crash in mode m{i % 3}" if i >= 18 and i % 2 == 0 else f"feat: engine step {i}"
        )
        trailers = (("Co-authored-by", "Claude <noreply@anthropic.com>"),) if i == 22 else ()
        commits.append(Commit(day.isoformat(), author, message, changes, trailers=trailers))
        if i == 8:
            commits.append(
                Commit(
                    (day + timedelta(hours=3)).isoformat(),
                    BOT,
                    "chore(deps): bump requests",
                    {"requirements.txt": "requests==2.32.0\n"},
                )
            )
        if i == 10:
            mass = {f"src/generated/table_{n:03d}.py": f"VALUE_{n} = {n}\n" for n in range(110)}
            commits.append(
                Commit(
                    (day + timedelta(hours=5)).isoformat(),
                    FINN,
                    "style: reformat generated tables",
                    dict(mass),
                )
            )
        if i == 14:
            rework_day = day + timedelta(days=7)
            commits.append(
                Commit(
                    rework_day.isoformat(),
                    FINN,
                    "refactor: rewrite engine step",
                    {"src/core/engine.py": _engine(i + 100)},
                )
            )
    return tuple(commits)


SPEC = RepoSpec(name="history-hotspot", commits=_commits())
