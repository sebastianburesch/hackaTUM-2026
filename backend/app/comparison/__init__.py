"""BE-26 · Vergleich (Steckbrief: IMPLEMENTATION_GUIDE_V2.md, Abschnitt 26). Owned by BE-26.

Contract fixed by the backbone (the API and the ``compare`` handler call exactly these two functions):

- ``presets(git, head_sha)`` → compare presets for ``GET /projects/{pid}/compare-presets``
- ``compare(ctx)`` → ``Comparison`` model (stored in ``comparisons.data``)

Until BE-26 delivers, ``presets`` returns no presets and ``compare`` raises ``NotImplementedError``, which the
handler reports as ``not_implemented``. Uses only domain logic and artifacts (Abschnitt 20).
"""

from dataclasses import dataclass

from app.domain.models.comparison import ComparePreset, Comparison
from app.ports.artifacts import ArtifactReader
from app.ports.git import GitPort
from app.ports.services import LinkProvider


@dataclass(frozen=True)
class ComparisonContext:
    base: ArtifactReader
    head: ArtifactReader
    base_analysis_id: str
    head_analysis_id: str
    git: GitPort | None
    """Rename map via ``git.diff_names(base_sha, head_sha)``; ``None`` for system comparisons."""
    links: LinkProvider
    preset: str | None
    seed: int


def presets(git: GitPort | None, head_sha: str | None) -> tuple[ComparePreset, ...]:
    return ()


def compare(ctx: ComparisonContext) -> Comparison:
    raise NotImplementedError("BE-26 (Vergleich) is not implemented yet")
