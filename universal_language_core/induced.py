"""Weighted multilingual concept graph induced from corpus evidence.

The ordinary :class:`~universal_language_core.core.LanguageCore` is a crisp
architecture: a surface maps to a *set* of concept ids and the algebra is set
algebra.  This module exposes the induced layer that sits underneath it.

Nothing here is a hand-written concept list.  A concept is an interlingual
wordnet synset (``ili:...``); a surface carries a *vector* of membership
degrees produced by accumulating observed translation edges (ConceptNet) and
dictionary translations (Wiktextract).  ``degree`` is normalised within the
surface (the strongest concept is 1.0); ``support`` is the raw evidence, so a
surface seen once is distinguishable from a surface seen a thousand times.

The algebra is a genuine fuzzy relation algebra:

* ``t_norm`` / ``t_conorm`` are the product/max pair (also willing to use
  minimum for a max-min semiring);
* :meth:`compose` is max-t composition;
* :meth:`closure` is the reflexive-transitive closure;
* :meth:`image` applies a relation to a fuzzy concept vector.

All degrees come from data.  No 0.75-style prior is used anywhere.
"""

from __future__ import annotations

import gzip
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Iterator

PROTOCOL = "induced-langcore-v1"
DEFAULT_PATH = Path(__file__).resolve().parents[1] / "fixtures" / "induced" / "induced-v1.jsonl.gz"


def normalize_key(surface: str) -> str:
    return str(surface).replace("_", " ").strip().lower()


def t_norm_product(a: float, b: float) -> float:
    return a * b


def t_norm_min(a: float, b: float) -> float:
    return min(a, b)


@dataclass(frozen=True)
class Degree:
    concept_id: str
    degree: float
    support: float

    def to_dict(self) -> dict[str, Any]:
        return {
            "concept_id": self.concept_id,
            "degree": round(self.degree, 6),
            "support": round(self.support, 6),
        }


@dataclass(frozen=True)
class SurfaceHit:
    lang: str
    surface: str
    degree: float
    support: float


class InducedCore:
    """A sparse, weighted concept graph with fuzzy membership vectors."""

    def __init__(
        self,
        *,
        concepts: dict[str, dict[str, Any]] | None = None,
        membership: dict[tuple[str, str], list[Degree]] | None = None,
        out_relations: dict[str, dict[str, dict[str, float]]] | None = None,
    ) -> None:
        self.concepts: dict[str, dict[str, Any]] = concepts or {}
        self._membership: dict[tuple[str, str], list[Degree]] = membership or {}
        self._out: dict[str, dict[str, dict[str, float]]] = out_relations or {}
        # The reverse index duplicates every membership row as a SurfaceHit.
        # It is built on first use: read-only membership/relation consumers
        # should not pay that memory cost.
        self._by_concept: dict[str, list[SurfaceHit]] | None = None

    def _index_surfaces(self) -> dict[str, list[SurfaceHit]]:
        if self._by_concept is None:
            index: dict[str, list[SurfaceHit]] = {}
            for (lang, surface), degrees in self._membership.items():
                for row in degrees:
                    index.setdefault(row.concept_id, []).append(
                        SurfaceHit(lang, surface, row.degree, row.support)
                    )
            self._by_concept = index
        return self._by_concept

    # ------------------------------------------------------------------
    # loading
    # ------------------------------------------------------------------
    @classmethod
    def from_path(cls, path: str | Path = DEFAULT_PATH) -> "InducedCore":
        path = Path(path)
        opener = gzip.open if path.suffix == ".gz" else open
        with opener(path, "rt", encoding="utf-8") as handle:
            return cls.from_lines(handle)

    @classmethod
    def from_lines(cls, lines: Iterable[str]) -> "InducedCore":
        concepts: dict[str, dict[str, Any]] = {}
        membership: dict[tuple[str, str], list[Degree]] = {}
        out: dict[str, dict[str, dict[str, float]]] = {}
        # Membership rows repeat the same ~118k concept ids millions of times.
        # Interning collapses those to one string object per id.
        pool: dict[str, str] = {}

        def intern(value: str) -> str:
            return pool.setdefault(value, value)

        for line in lines:
            line = line.strip()
            if not line:
                continue
            row = json.loads(line)
            kind = row.get("t")
            if kind == "c":
                cid = intern(str(row["id"]))
                concepts[cid] = {
                    "id": cid,
                    "ili": str(row.get("i") or ""),
                    "pos": str(row.get("p") or ""),
                    "lexfile": str(row.get("x") or ""),
                    "gloss": str(row.get("g") or ""),
                    "lemmas": [str(x) for x in row.get("l") or ()],
                }
            elif kind == "r":
                src = intern(str(row["s"]))
                rel = str(row["p"])
                dst = intern(str(row["o"]))
                weight = float(row.get("w", 1.0))
                out.setdefault(src, {}).setdefault(rel, {})[dst] = max(
                    weight, out.setdefault(src, {}).setdefault(rel, {}).get(dst, 0.0)
                )
            elif kind == "m":
                key = (str(row["l"]), normalize_key(row["x"]))
                degrees = [
                    Degree(intern(str(cid)), float(degree), float(support))
                    for cid, degree, support in row.get("m") or ()
                ]
                degrees.sort(key=lambda d: (-d.degree, -d.support, d.concept_id))
                membership[key] = degrees
        return cls(concepts=concepts, membership=membership, out_relations=out)

    # ------------------------------------------------------------------
    # basic queries
    # ------------------------------------------------------------------
    def __len__(self) -> int:
        return len(self.concepts)

    def concept(self, concept_id: str) -> dict[str, Any] | None:
        return self.concepts.get(concept_id)

    def languages(self) -> tuple[str, ...]:
        return tuple(sorted({lang for lang, _ in self._membership}))

    def membership(
        self,
        lang: str,
        surface: str,
        *,
        top_k: int | None = None,
        min_degree: float = 0.0,
    ) -> list[Degree]:
        rows = self._membership.get((lang, normalize_key(surface)), ())
        if min_degree > 0.0:
            rows = [row for row in rows if row.degree >= min_degree]
        return list(rows[:top_k] if top_k is not None else rows)

    def best(self, lang: str, surface: str) -> Degree | None:
        rows = self.membership(lang, surface)
        return rows[0] if rows else None

    def surfaces(
        self,
        concept_id: str,
        *,
        lang: str | None = None,
        top_k: int | None = None,
    ) -> list[SurfaceHit]:
        rows = self._index_surfaces().get(concept_id, ())
        if lang is not None:
            rows = [row for row in rows if row.lang == lang]
        rows = sorted(rows, key=lambda row: (-row.degree, -row.support, row.surface))
        return list(rows[:top_k] if top_k is not None else rows)

    def relations(
        self, concept_id: str, *, rel: str | None = None
    ) -> list[tuple[str, str, float]]:
        rows: list[tuple[str, str, float]] = []
        for name, targets in self._out.get(concept_id, {}).items():
            if rel is not None and name != rel:
                continue
            rows.extend((name, dst, weight) for dst, weight in targets.items())
        rows.sort(key=lambda item: (-item[2], item[0], item[1]))
        return rows

    def relation_matrix(self, rel: str) -> dict[str, dict[str, float]]:
        out: dict[str, dict[str, float]] = {}
        for src, by_rel in self._out.items():
            targets = by_rel.get(rel)
            if targets:
                out[src] = dict(targets)
        return out

    def relation_types(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for by_rel in self._out.values():
            for name, targets in by_rel.items():
                counts[name] = counts.get(name, 0) + len(targets)
        return dict(sorted(counts.items(), key=lambda kv: -kv[1]))

    # ------------------------------------------------------------------
    # fuzzy algebra
    # ------------------------------------------------------------------
    @staticmethod
    def union(
        a: dict[str, dict[str, float]],
        b: dict[str, dict[str, float]],
    ) -> dict[str, dict[str, float]]:
        out = {src: dict(row) for src, row in a.items()}
        for src, row in b.items():
            target = out.setdefault(src, {})
            for dst, weight in row.items():
                target[dst] = max(target.get(dst, 0.0), weight)
        return out

    @staticmethod
    def intersection(
        a: dict[str, dict[str, float]],
        b: dict[str, dict[str, float]],
    ) -> dict[str, dict[str, float]]:
        out: dict[str, dict[str, float]] = {}
        for src, row in a.items():
            other = b.get(src)
            if not other:
                continue
            shared = {
                dst: min(weight, other[dst])
                for dst, weight in row.items()
                if dst in other
            }
            if shared:
                out[src] = shared
        return out

    @staticmethod
    def converse(rel: dict[str, dict[str, float]]) -> dict[str, dict[str, float]]:
        out: dict[str, dict[str, float]] = {}
        for src, row in rel.items():
            for dst, weight in row.items():
                out.setdefault(dst, {})[src] = weight
        return out

    @staticmethod
    def compose(
        a: dict[str, dict[str, float]],
        b: dict[str, dict[str, float]],
        *,
        tnorm: Callable[[float, float], float] = t_norm_product,
    ) -> dict[str, dict[str, float]]:
        """Max-t composition of two sparse fuzzy relations."""
        out: dict[str, dict[str, float]] = {}
        for src, row in a.items():
            acc: dict[str, float] = {}
            for mid, left in row.items():
                for dst, right in b.get(mid, {}).items():
                    value = tnorm(left, right)
                    if value > acc.get(dst, 0.0):
                        acc[dst] = value
            if acc:
                out[src] = acc
        return out

    def closure(
        self,
        rel: dict[str, dict[str, float]],
        *,
        max_iter: int = 64,
        eps: float = 1e-9,
        reflexive: bool = True,
        tnorm: Callable[[float, float], float] = t_norm_product,
    ) -> dict[str, dict[str, float]]:
        """Reflexive-transitive closure in the max-t semiring.

        The iteration is ``R <- R union (R o R)``.  Because degrees live in
        ``[0, 1]`` and the t-norm is monotone, the sequence is monotone and
        bounded, so it converges; ``max_iter`` is a hard safety bound.
        """
        current = {src: dict(row) for src, row in rel.items()}
        if reflexive:
            nodes = set(current)
            for row in rel.values():
                nodes.update(row)
            for node in nodes:
                current.setdefault(node, {})[node] = 1.0
        for _ in range(max_iter):
            step = self.compose(current, current, tnorm=tnorm)
            merged = self.union(current, step)
            changed = False
            for src, row in merged.items():
                previous = current.get(src, {})
                for dst, weight in row.items():
                    if weight - previous.get(dst, 0.0) > eps:
                        changed = True
                        break
                if changed:
                    break
            current = merged
            if not changed:
                break
        return current

    @staticmethod
    def image(
        vector: dict[str, float],
        rel: dict[str, dict[str, float]],
        *,
        tnorm: Callable[[float, float], float] = t_norm_product,
    ) -> dict[str, float]:
        """Apply a relation to a fuzzy concept vector (max-t product)."""
        out: dict[str, float] = {}
        for mid, left in vector.items():
            for dst, right in rel.get(mid, {}).items():
                value = tnorm(left, right)
                if value > out.get(dst, 0.0):
                    out[dst] = value
        return out

    def path_degree(
        self,
        source: str,
        target: str,
        *,
        rel: str = "hypernym",
        max_depth: int = 8,
    ) -> float:
        """Strongest max-product path degree between two concepts."""
        frontier = {source: 1.0}
        best = 0.0
        for _ in range(max_depth):
            nxt: dict[str, float] = {}
            for concept, weight in frontier.items():
                for dst, edge in self._out.get(concept, {}).get(rel, {}).items():
                    value = weight * edge
                    if value > nxt.get(dst, 0.0):
                        nxt[dst] = value
            if target in nxt and nxt[target] > best:
                best = nxt[target]
            frontier = nxt
            if not frontier:
                break
        return best

    # ------------------------------------------------------------------
    # diagnostics
    # ------------------------------------------------------------------
    def entropy(self, lang: str, surface: str) -> float | None:
        rows = self.membership(lang, surface)
        total = sum(row.degree for row in rows)
        if total <= 0:
            return None
        probs = [row.degree / total for row in rows]
        return -sum(p * math.log(p) for p in probs if p > 0)

    def coverage(self) -> dict[str, Any]:
        by_lang: dict[str, int] = {}
        for lang, _surface in self._membership:
            by_lang[lang] = by_lang.get(lang, 0) + 1
        return {
            "concepts": len(self.concepts),
            "surfaces": len(self._membership),
            "languages": len(by_lang),
            "by_language": dict(sorted(by_lang.items(), key=lambda kv: -kv[1])),
        }

    def stats(self) -> dict[str, Any]:
        return {
            "protocol": PROTOCOL,
            **self.coverage(),
            "memberships": sum(len(rows) for rows in self._membership.values()),
            "relations": sum(
                len(targets) for by_rel in self._out.values() for targets in by_rel.values()
            ),
            "relation_types": self.relation_types(),
        }

    def __iter__(self) -> Iterator[str]:
        return iter(self.concepts)
