"""Text-based measurements used when a dedicated parser is unavailable."""

import ast
import itertools
import re
from collections import Counter
from collections.abc import Iterable
from typing import Literal

from app.domain.algorithms.similarity import MinHasher, shingles, tokenize
from app.domain.models.common import LineSpan
from app.domain.models.parse import (
    FunctionComplexity,
    LocEntry,
    StyleFingerprint,
    UniversalFile,
    UniversalFunction,
)

HASH_COMMENTS = frozenset({"python", "ruby", "shell", "perl", "r", "julia", "elixir"})
DASH_COMMENTS = frozenset({"sql", "lua", "haskell"})
CURLY_FUNCTION = re.compile(
    r"^\s*(?:(?:public|private|protected|static|export|default|async|pub|unsafe|final|inline|internal)\s+)*"
    r"(?:(?:function|func|fun|fn|[\w.<>,\[\]?*&]+)\s+)([\w$]+)\s*\(([^()]*)\)"
    r"\s*(?:[^;{}=]*?)\{"
)
BRANCHES = re.compile(r"\b(?:if|for|while|case|catch|except|elif)\b|&&|\|\|")
QUOTES = re.compile(r"""('(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*")""")
CAMEL = re.compile(r"[a-z][A-Za-z0-9]*$")
SNAKE = re.compile(r"[a-z_][a-z0-9_]*$")


def measure_loc(path: str, language: str, text: str) -> LocEntry:
    blank = comment = code = 0
    marker = "#" if language in HASH_COMMENTS else "--" if language in DASH_COMMENTS else "//"
    block: str | None = None
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped:
            blank += 1
            continue
        if block is not None:
            _, end, rest = stripped.partition(block)
            if end:
                block = None
            if not rest.strip():
                comment += 1
                continue
            stripped = rest.strip()
        if stripped.startswith(marker):
            comment += 1
        elif stripped.startswith(("/*", "<!--")):
            closing = "*/" if stripped.startswith("/*") else "-->"
            _, end, rest = stripped.partition(closing)
            if not end:
                block = closing
            if rest.strip():
                code += 1
            else:
                comment += 1
        else:
            code += 1
    return LocEntry(path=path, language=language, code=code, comment=comment, blank=blank)


def python_functions(text: str) -> Iterable[tuple[str, int, int, int, int]]:
    try:
        tree = ast.parse(text)
    except (ValueError, SyntaxError, RecursionError):
        return
    nodes = (ast.FunctionDef, ast.AsyncFunctionDef)
    for node in ast.walk(tree):
        if not isinstance(node, nodes):
            continue
        branches = 1
        stack: list[ast.AST] = list(node.body)
        while stack:
            current = stack.pop()
            if isinstance(current, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
                continue
            if isinstance(current, (ast.If, ast.For, ast.AsyncFor, ast.While, ast.IfExp, ast.ExceptHandler)):
                branches += 1
            elif isinstance(current, ast.BoolOp):
                branches += len(current.values) - 1
            elif isinstance(current, ast.comprehension):
                branches += 1 + len(current.ifs)
            elif isinstance(current, ast.Match):
                branches += len(current.cases) - 1
            stack.extend(ast.iter_child_nodes(current))
        args = node.args
        count = len(args.args) + len(args.posonlyargs) + len(args.kwonlyargs)
        count += int(args.vararg is not None) + int(args.kwarg is not None)
        yield node.name, node.lineno, node.end_lineno or node.lineno, count, branches


def curly_functions(text: str) -> Iterable[tuple[str, int, int, int, int]]:
    lines = text.splitlines()
    for i, line in enumerate(lines):
        candidate = line
        if i + 1 < len(lines) and lines[i + 1].strip() == "{":
            candidate += " {"
        match = CURLY_FUNCTION.match(candidate)
        if not match or match[1] in {"if", "for", "while", "switch", "catch", "with"}:
            continue
        start = i
        depth = 0
        seen = False
        end = i
        for j in range(i, len(lines)):
            stripped = QUOTES.sub("", lines[j]).partition("//")[0]
            entered = stripped.count("{")
            seen |= entered > 0
            depth += entered - stripped.count("}")
            end = j
            if seen and depth <= 0:
                break
        if seen and depth == 0:
            params = len(match[2].split(",")) if match[2].strip() else 0
            body = "\n".join(lines[start : end + 1])
            yield match[1], start + 1, end + 1, params, 1 + len(BRANCHES.findall(QUOTES.sub("", body)))


def measure_functions(path: str, language: str, text: str) -> tuple[FunctionComplexity, ...]:
    lines = text.splitlines()
    found = python_functions(text) if language == "python" else curly_functions(text)
    return tuple(
        FunctionComplexity(
            path=path,
            name=name,
            long_name=name,
            span=LineSpan(start_line=start, end_line=end),
            ccn=branches,
            nloc=measure_loc(path, language, body).code,
            tokens=len(tokenize(body)),
            parameters=params,
            max_nesting=max(indent_depths(body.splitlines(), 4), default=0),
        )
        for name, start, end, params, branches in sorted(found, key=lambda item: (item[1], item[0]))
        for body in ("\n".join(lines[start - 1 : end]),)
    )


def indent_depths(lines: list[str], width: int) -> list[int]:
    levels = [0]
    depths: list[int] = []
    for line in lines:
        if not line.strip() or line.lstrip().startswith(("*", "//", "#", "/*")):
            continue
        leading = len(line) - len(line.lstrip(" \t"))
        offset = len(line[:leading].expandtabs(width))
        while levels[-1] > offset:
            levels.pop()
        if offset > levels[-1]:
            levels.append(offset)
        depths.append(len(levels) - 1)
    return depths


def style(text: str, language: str, names: tuple[str, ...]) -> StyleFingerprint:
    lines = text.splitlines()
    indentation = [
        line[: len(line) - len(line.lstrip(" \t"))]
        for line in lines
        if line.strip() and not line.lstrip().startswith("*")
    ]
    tabs = any("\t" in prefix for prefix in indentation)
    spaces = any(" " in prefix for prefix in indentation)
    indent: Literal["tabs", "spaces", "mixed"] | None = (
        "mixed" if tabs and spaces else "tabs" if tabs else "spaces" if spaces else None
    )
    increments = Counter(
        len(after) - len(before)
        for before, after in itertools.pairwise(indentation)
        if not (set(before + after) - {" "}) and len(after) > len(before)
    )
    width = min(increments, key=lambda x: (-increments[x], x)) if increments else None
    indentation_width: Literal[2, 4, 8, "other"] | None
    match width:
        case 2:
            indentation_width = 2
        case 4:
            indentation_width = 4
        case 8:
            indentation_width = 8
        case None:
            indentation_width = None
        case _:
            indentation_width = "other"
    crlf = text.count("\r\n")
    lf = text.count("\n") - crlf
    line_endings: Literal["lf", "crlf", "mixed"] | None = (
        "mixed" if crlf and lf else "crlf" if crlf else "lf" if lf else None
    )
    strings = QUOTES.findall(text)
    quote_styles = {value[0] for value in strings}
    quotes: Literal["single", "double", "mixed"] | None = None
    if len(strings) >= 5:
        quotes = "mixed" if len(quote_styles) > 1 else "single" if "'" in quote_styles else "double"
    statements = [
        line.strip()
        for line in lines
        if line.strip()
        and re.match(r"\s*(?:return|import|export|let|const|var|throw|[\w$.]+\s*\()", line)
        and not line.rstrip().endswith(("{", ",", "(", ":"))
    ]
    semicolons: Literal["always", "never", "mixed"] | None = None
    if language in {"javascript", "typescript", "svelte", "vue"} and len(statements) >= 10:
        count = sum(statement.endswith(";") for statement in statements)
        semicolons = "always" if count == len(statements) else "mixed" if count else "never"
    same = sum(line.rstrip().endswith("{") and line.strip() != "{" for line in lines)
    next_line = sum(line.strip() == "{" for line in lines)
    brace_style: Literal["same_line", "next_line"] | None = None
    if same + next_line >= 5:
        brace_style = "same_line" if same >= next_line else "next_line"
    convention = SNAKE if language in {"python", "ruby", "rust"} else CAMEL
    return StyleFingerprint(
        indent=indent,
        indent_width=indentation_width,
        line_endings=line_endings,
        long_line_share=sum(len(line) > 120 for line in lines) / len(lines) if lines else None,
        trailing_whitespace_share=sum(line.endswith((" ", "\t")) for line in lines) / len(lines)
        if lines
        else None,
        quotes=quotes,
        semicolons=semicolons,
        brace_style=brace_style,
        naming_violation_share=sum(not convention.fullmatch(name) for name in names) / len(names)
        if names
        else None,
    )


def universal(
    path: str,
    language: str,
    text: str,
    functions: tuple[tuple[str, LineSpan], ...],
    hasher: MinHasher,
    shingle_size: int,
) -> UniversalFile:
    fingerprint = style(text, language, tuple(name for name, _ in functions))
    lines = text.splitlines()
    width = fingerprint.indent_width
    depths = indent_depths(lines, width if isinstance(width, int) else 4)
    nesting = max(depths, default=0)
    return UniversalFile(
        path=path,
        language=language,
        indent_complexity_sum=sum(depths),
        indent_complexity_max=nesting,
        nesting_max=nesting,
        style=fingerprint,
        functions=tuple(
            UniversalFunction(
                name=name,
                span=span,
                minhash=hasher.signature(
                    shingles(tokenize("\n".join(lines[span.start_line - 1 : span.end_line])), shingle_size)
                ),
            )
            for name, span in functions
        ),
    )
