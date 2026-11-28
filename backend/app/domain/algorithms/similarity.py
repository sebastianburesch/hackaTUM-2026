"""Near-duplicate detection (Abschnitt 15, BE-02/BE-13/BE-26): token shingles, MinHash signatures with fixed
seeds (Broder 1997), LSH banding and Jaccard estimation [POC: ``minhash.py``]."""

import hashlib
import re
from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence

import numpy as np

_TOKEN = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\d+(?:\.\d+)?|[^\sA-Za-z0-9_]")
MERSENNE_PRIME = (1 << 61) - 1
MAX_HASH = (1 << 32) - 1
DEFAULT_PERMUTATIONS = 64
DEFAULT_SHINGLE = 5


def tokenize(text: str) -> list[str]:
    """Identifiers, numbers and single punctuation characters; whitespace is dropped."""
    return _TOKEN.findall(text)


def stable_hash(text: str) -> int:
    """32-bit hash independent of ``PYTHONHASHSEED``."""
    return int.from_bytes(hashlib.blake2b(text.encode("utf-8"), digest_size=4).digest(), "big")


def shingles(tokens: Sequence[str], k: int = DEFAULT_SHINGLE) -> set[int]:
    if k <= 0:
        raise ValueError("k must be > 0")
    if len(tokens) < k:
        return {stable_hash(" ".join(tokens))} if tokens else set()
    return {stable_hash(" ".join(tokens[i : i + k])) for i in range(len(tokens) - k + 1)}


class MinHasher:
    """Universal hashing ``(a·x + b) mod p`` with permutations drawn from a fixed seed."""

    def __init__(self, num_perm: int = DEFAULT_PERMUTATIONS, seed: int = 42) -> None:
        if num_perm <= 0:
            raise ValueError("num_perm must be > 0")
        rng = np.random.default_rng(seed)
        self.num_perm = num_perm
        self._a = rng.integers(1, MERSENNE_PRIME, size=num_perm, dtype=np.uint64)
        self._b = rng.integers(0, MERSENNE_PRIME, size=num_perm, dtype=np.uint64)

    def signature(self, items: Iterable[int]) -> tuple[int, ...]:
        values = sorted(set(items))
        if not values:
            return tuple([MAX_HASH] * self.num_perm)
        result = [MAX_HASH] * self.num_perm
        a = [int(x) for x in self._a]
        b = [int(x) for x in self._b]
        for value in values:
            for i in range(self.num_perm):
                hashed = ((a[i] * value + b[i]) % MERSENNE_PRIME) & MAX_HASH
                if hashed < result[i]:
                    result[i] = hashed
        return tuple(result)


def estimate_jaccard(a: Sequence[int], b: Sequence[int]) -> float:
    if len(a) != len(b) or not a:
        raise ValueError("signatures must be non-empty and of equal length")
    return sum(1 for x, y in zip(a, b, strict=True) if x == y) / len(a)


def exact_jaccard(a: set[int], b: set[int]) -> float:
    union = a | b
    return 1.0 if not union else len(a & b) / len(union)


def lsh_candidates(signatures: Mapping[str, Sequence[int]], bands: int, rows: int) -> list[tuple[str, str]]:
    """Candidate pairs (sorted, ``a < b``) that collide in at least one band."""
    if bands <= 0 or rows <= 0:
        raise ValueError("bands and rows must be > 0")
    buckets: dict[tuple[int, tuple[int, ...]], list[str]] = defaultdict(list)
    for key in sorted(signatures):
        signature = signatures[key]
        if len(signature) < bands * rows:
            raise ValueError("signature shorter than bands × rows")
        for band in range(bands):
            buckets[(band, tuple(signature[band * rows : (band + 1) * rows]))].append(key)
    pairs: set[tuple[str, str]] = set()
    for members in buckets.values():
        for i in range(len(members)):
            for j in range(i + 1, len(members)):
                a, b = members[i], members[j]
                pairs.add((a, b) if a < b else (b, a))
    return sorted(pairs)
