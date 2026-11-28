"""Compare presets (BE-26): "Vor/nach KI (März 2025)", "Letzte 6 Monate", "Letztes Release vs. HEAD",
"Release A vs. Release B". Resolved deterministically from the mirror through the GitPort (never the wall clock:
"6 months" is relative to the HEAD commit date)."""

from datetime import datetime, timedelta

from app.comparison.config import load_config
from app.domain.models.comparison import ComparePreset
from app.ports.git import GitError, GitPort

NO_MIRROR = "Kein Repository-Spiegel verfügbar – Preset erst nach der ersten Analyse auflösbar."


def _unavailable(preset_id: str, label: str, reason: str) -> ComparePreset:
    return ComparePreset(
        id=preset_id, label=label, base_sha=None, head_sha=None, available=False, reason=reason
    )


LABELS = {
    "ai-march-2025": "Vor/nach KI (März 2025)",
    "last-6-months": "Letzte 6 Monate",
    "last-release": "Letztes Release vs. HEAD",
    "tags": "Release A vs. Release B",
}


def presets(git: GitPort | None, head_sha: str | None) -> tuple[ComparePreset, ...]:
    if git is None:
        return tuple(_unavailable(pid, label, NO_MIRROR) for pid, label in LABELS.items())
    try:
        head = head_sha or git.resolve("HEAD")
        head_meta = git.commit_meta(head)
    except GitError as exc:
        return tuple(
            _unavailable(pid, label, f"HEAD nicht auflösbar: {exc}") for pid, label in LABELS.items()
        )
    cfg = load_config()
    result: list[ComparePreset] = []

    def between(pid: str, base: str | None, base_label: str, head_label: str, reason: str) -> None:
        if base is None or base == head:
            result.append(_unavailable(pid, LABELS[pid], reason))
        else:
            result.append(
                ComparePreset(
                    id=pid,
                    label=LABELS[pid],
                    base_sha=base,
                    head_sha=head,
                    base_label=base_label,
                    head_label=head_label,
                )
            )

    cutoff = cfg.ai_cutoff
    if head_meta.committer_date <= cutoff:
        result.append(
            _unavailable("ai-march-2025", LABELS["ai-march-2025"], "HEAD liegt vor dem 01.03.2025.")
        )
    else:
        between(
            "ai-march-2025",
            git.first_parent_before(head, cutoff),
            "letzter Commit vor 01.03.2025",
            "HEAD",
            "Keine Historie vor dem 01.03.2025.",
        )
    six = head_meta.committer_date - timedelta(days=182)
    between(
        "last-6-months",
        git.first_parent_before(head, six),
        "vor 6 Monaten",
        "HEAD",
        "Historie kürzer als 6 Monate.",
    )

    tags = [(name, sha) for name, sha in git.tags() if sha]
    dated: list[tuple[datetime, str, str]] = []
    for name, sha in tags:
        try:
            dated.append((git.commit_meta(sha).committer_date, name, sha))
        except GitError:
            continue
    dated.sort(key=lambda t: (t[0], t[1]))
    releases = [(name, sha) for date, name, sha in dated if sha != head and date <= head_meta.committer_date]
    if releases:
        name, sha = releases[-1]
        between("last-release", sha, name, "HEAD", "Kein Release-Tag vor HEAD.")
    else:
        result.append(_unavailable("last-release", LABELS["last-release"], "Keine Release-Tags gefunden."))
    if len(releases) >= 2:
        (a_name, a_sha), (b_name, b_sha) = releases[-2], releases[-1]
        result.append(
            ComparePreset(
                id="tags",
                label=LABELS["tags"],
                base_sha=a_sha,
                head_sha=b_sha,
                base_label=a_name,
                head_label=b_name,
            )
        )
    else:
        result.append(_unavailable("tags", LABELS["tags"], "Weniger als zwei Release-Tags."))
    return tuple(result)
