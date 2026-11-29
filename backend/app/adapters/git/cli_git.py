"""``GitPort`` over the git CLI, executed through the ``ToolRunner`` (Abschnitt 8.5).

Records are separated with ``%x1e``/``%x00`` [MVP: ``\\x1e``-separated records]; refs and paths are validated
and passed after ``--end-of-options``/``--`` so they are never interpreted as options.
"""

import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

from app.domain.repo_url import is_sha, validate_sha
from app.ports.git import (
    BlameLine,
    BlameOpts,
    CommitMeta,
    CommitRecord,
    GitError,
    Hunk,
    LogSpec,
    NameStatus,
    NumstatEntry,
    Trailer,
    TreeEntry,
)
from app.ports.tools import ToolInvocation, ToolName, ToolRunner

_REF_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._/\-]*(\^\{commit\})?$")
_META_FORMAT = "%H%x00%P%x00%aN%x00%aE%x00%aI%x00%cI%x00%s%x00%(trailers:unfold,separator=%x1f)"
_HUNK_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def _parse_date(text: str) -> datetime:
    return datetime.fromisoformat(text.strip()).astimezone(UTC)


def _parse_trailers(text: str) -> tuple[Trailer, ...]:
    trailers = []
    for item in text.split("\x1f"):
        if ":" in item:
            key, value = item.split(":", 1)
            if key.strip():
                trailers.append(Trailer(key=key.strip(), value=value.strip()))
    return tuple(trailers)


def _parse_meta(fields: list[str]) -> CommitMeta:
    sha, parents, name, email, adate, cdate, subject, trailers = (fields + [""] * 8)[:8]
    return CommitMeta(
        sha=sha,
        parents=tuple(p for p in parents.split() if p),
        author_name=name,
        author_email=email,
        author_date=_parse_date(adate),
        committer_date=_parse_date(cdate),
        subject=subject,
        trailers=_parse_trailers(trailers),
    )


def validate_ref(ref: str) -> str:
    if is_sha(ref):
        return ref
    if not _REF_RE.match(ref) or ".." in ref or ref.endswith((".lock", "/")):
        raise GitError(f"invalid ref {ref!r}")
    return ref


def validate_path(path: str) -> str:
    if not path or path.startswith(("/", "-")) or "\\" in path or "\x00" in path:
        raise GitError(f"invalid repository path {path!r}")
    if any(part in ("", ".", "..") for part in path.split("/")):
        raise GitError(f"invalid repository path {path!r}")
    return path


class CliGit:
    def __init__(self, tools: ToolRunner, git_dir: Path, *, timeout_s: int = 900) -> None:
        self._tools = tools
        self._git_dir = git_dir.resolve()
        self._timeout = timeout_s

    def _run(
        self, *args: str, max_output: int = 512 * 1024 * 1024, ok: tuple[int, ...] = (0,)
    ) -> tuple[int, bytes]:
        out = self._tools.run(
            ToolInvocation(
                tool=ToolName.GIT,
                args=(f"--git-dir={self._git_dir}", *args),
                cwd=self._git_dir,
                timeout_s=self._timeout,
                max_output_bytes=max_output,
            )
        )
        if out.exit_code not in ok:
            raise GitError(
                f"git {args[0]} failed ({out.exit_code}): {out.stderr[-2000:].decode(errors='replace')}"
            )
        return out.exit_code, out.stdout

    def _text(self, *args: str) -> str:
        return self._run(*args)[1].decode("utf-8", errors="replace")

    # --- refs and metadata -------------------------------------------------------------------------------
    def resolve(self, ref: str) -> str:
        ref = validate_ref(ref)
        target = ref if ref.endswith("^{commit}") else f"{ref}^{{commit}}"
        sha = self._text("rev-parse", "--verify", "--end-of-options", target).strip()
        if not is_sha(sha):
            raise GitError(f"could not resolve {ref!r}")
        return sha

    def commit_meta(self, sha: str) -> CommitMeta:
        text = self._text("show", "-s", f"--format={_META_FORMAT}", "--end-of-options", validate_ref(sha))
        return _parse_meta(text.rstrip("\n").split("\x00"))

    def log(self, head: str, spec: LogSpec) -> Iterator[CommitRecord]:
        args = ["log", f"--format=%x1e{_META_FORMAT}%x00"]
        if spec.no_merges:
            args.append("--no-merges")
        if spec.first_parent:
            args.append("--first-parent")
        if spec.numstat:
            args += ["--numstat", "-z"]
        if spec.renames:
            args.append("-M")
        if spec.max_count is not None:
            args.append(f"--max-count={spec.max_count}")
        if spec.since_days is not None or spec.until_days is not None:
            head_date = self.commit_meta(head).committer_date
            if spec.since_days is not None:
                args.append(f"--since={(head_date - timedelta(days=spec.since_days)).isoformat()}")
            if spec.until_days is not None:
                args.append(f"--until={(head_date - timedelta(days=spec.until_days)).isoformat()}")
        args += ["--end-of-options", validate_ref(head), "--"]
        args += [validate_path(p) for p in spec.paths]
        raw = self._run(*args)[1].decode("utf-8", errors="replace")
        for record in raw.split("\x1e"):
            if not record.strip("\x00\n"):
                continue
            fields = record.split("\x00")
            meta = _parse_meta(fields[:8])
            yield CommitRecord(meta=meta, files=_parse_numstat(fields[8:]) if spec.numstat else ())

    # --- trees and blobs ---------------------------------------------------------------------------------
    def ls_tree(self, sha: str) -> Iterator[TreeEntry]:
        raw = self._run("ls-tree", "-r", "-l", "-z", "--full-tree", validate_ref(sha))[1]
        for item in raw.split(b"\x00"):
            if not item:
                continue
            header, _, path = item.partition(b"\t")
            mode, kind, blob, size = header.decode().split(maxsplit=3)
            if kind not in ("blob", "commit"):
                continue
            yield TreeEntry(
                path=path.decode("utf-8", errors="surrogateescape"),
                blob=blob,
                mode=mode,
                size=int(size) if size.strip().isdigit() else -1,
            )

    def read_blob(self, blob: str, max_bytes: int) -> bytes:
        if not re.fullmatch(r"[0-9a-f]{40}", blob):
            raise GitError(f"invalid blob id {blob!r}")
        return self._run("cat-file", "blob", blob, max_output=max_bytes)[1]

    def show(self, sha: str, path: str) -> bytes | None:
        code, data = self._run("show", f"{validate_ref(sha)}:{validate_path(path)}", ok=(0, 128))
        return data if code == 0 else None

    # --- history detail ----------------------------------------------------------------------------------
    def blame(self, sha: str, path: str, opts: BlameOpts) -> list[BlameLine]:
        args = ["blame", "--line-porcelain"]
        if opts.ignore_whitespace:
            args.append("-w")
        if opts.detect_copies:
            args.append("-C")
        if opts.line_range is not None:
            args.append(f"-L{opts.line_range[0]},{opts.line_range[1]}")
        for rev in opts.ignore_revs:
            args += ["--ignore-rev", validate_sha(rev)]
        args += [validate_ref(sha), "--", validate_path(path)]
        return _parse_blame(self._text(*args))

    def diff_names(self, base: str, head: str) -> list[NameStatus]:
        raw = self._text("diff", "-M", "--name-status", "-z", validate_ref(base), validate_ref(head), "--")
        parts = raw.split("\x00")
        result: list[NameStatus] = []
        i = 0
        while i < len(parts) and parts[i]:
            status = parts[i]
            code = status[0]
            similarity = int(status[1:]) if len(status) > 1 and status[1:].isdigit() else None
            if code in ("R", "C"):
                result.append(NameStatus(code, parts[i + 2], parts[i + 1], similarity))  # type: ignore[arg-type]
                i += 3
            else:
                result.append(NameStatus(code, parts[i + 1]))  # type: ignore[arg-type]
                i += 2
        return result

    def diff_unified0(self, base: str, head: str, path: str) -> list[Hunk]:
        text = self._text("diff", "-U0", validate_ref(base), validate_ref(head), "--", validate_path(path))
        hunks = []
        for line in text.splitlines():
            match = _HUNK_RE.match(line)
            if match:
                old_start, old_count, new_start, new_count = match.groups()
                hunks.append(Hunk(int(old_start), int(old_count or 1), int(new_start), int(new_count or 1)))
        return hunks

    def first_commit_with(self, sha: str, path: str) -> CommitMeta | None:
        text = self._text(
            "log",
            "--diff-filter=A",
            "--reverse",
            f"--format={_META_FORMAT}%x1e",
            validate_ref(sha),
            "--",
            validate_path(path),
        )
        first = text.split("\x1e", 1)[0].strip("\n")
        return _parse_meta(first.split("\x00")) if first else None

    def ls_remote_head(self, url: str) -> str:
        if not url.startswith("https://"):
            raise GitError("ls-remote only for https URLs")
        text = self._text("ls-remote", "--end-of-options", url, "HEAD")
        sha = text.split("\t", 1)[0].strip()
        if not is_sha(sha):
            raise GitError("remote HEAD not found")
        return sha

    def first_parent_before(self, head: str, before: datetime) -> str | None:
        text = self._text(
            "rev-list",
            "--first-parent",
            "-1",
            f"--before={before.astimezone(UTC).isoformat()}",
            "--end-of-options",
            validate_ref(head),
        ).strip()
        return text if is_sha(text) else None

    def tags(self) -> list[tuple[str, str]]:
        text = self._text(
            "for-each-ref", "--format=%(refname:short)%00%(objectname)%00%(*objectname)", "refs/tags"
        )
        result = []
        for line in text.splitlines():
            name, obj, peeled = ([*line.split("\x00"), "", ""])[:3]
            sha = peeled or obj
            if name and is_sha(sha):
                result.append((name, sha))
        return sorted(result)

    def merged_by(self, head: str, sha: str) -> str | None:
        text = self._text(
            "rev-list",
            "--first-parent",
            "--ancestry-path",
            "--end-of-options",
            f"{validate_sha(sha)}..{validate_ref(head)}",
        )
        chain = [line for line in text.split() if is_sha(line)]
        if not chain:
            return None
        oldest = chain[-1]
        parents = self.commit_meta(oldest).parents
        # ``sha`` is the first parent of the oldest descendant: it lies on the first-parent chain itself.
        return None if not parents or parents[0] == sha else oldest


def _parse_numstat(fields: list[str]) -> tuple[NumstatEntry, ...]:
    """``-z --numstat``: ``added\\tdeleted\\tpath\\0`` or, for renames, ``added\\tdeleted\\t\\0old\\0new\\0``."""
    entries: list[NumstatEntry] = []
    i = 0
    while i < len(fields):
        item = fields[i].lstrip("\n")
        if not item:
            i += 1
            continue
        parts = item.split("\t")
        if len(parts) != 3:
            i += 1
            continue
        added, deleted, path = parts
        a = None if added == "-" else int(added)
        d = None if deleted == "-" else int(deleted)
        if path:
            entries.append(NumstatEntry(path=path, added=a, deleted=d))
            i += 1
        else:
            old, new = fields[i + 1], fields[i + 2]
            entries.append(NumstatEntry(path=new, added=a, deleted=d, old_path=old))
            i += 3
    return tuple(entries)


def _parse_blame(text: str) -> list[BlameLine]:
    lines: list[BlameLine] = []
    sha = ""
    original_line = final_line = 0
    email = ""
    author_time = 0
    path = ""
    for line in text.splitlines():
        if line.startswith("\t"):
            lines.append(
                BlameLine(
                    line=final_line,
                    commit_sha=sha,
                    author_email=email,
                    author_date=datetime.fromtimestamp(author_time, UTC),
                    original_line=original_line,
                    original_path=path,
                )
            )
            continue
        head = line.split(" ")
        if len(head) >= 3 and re.fullmatch(r"[0-9a-f]{40}", head[0]):
            sha, original_line, final_line = head[0], int(head[1]), int(head[2])
        elif line.startswith("author-mail "):
            email = line[len("author-mail ") :].strip("<>")
        elif line.startswith("author-time "):
            author_time = int(line.split(" ", 1)[1])
        elif line.startswith("filename "):
            path = line[len("filename ") :]
    return lines
