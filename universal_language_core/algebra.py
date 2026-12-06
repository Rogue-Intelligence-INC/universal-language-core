"""Set algebra over canonical concept ids.

Everything here is language-free by construction: a ``ConceptSet`` contains
opaque ids and never a surface string.  Rendering to a language happens in
``core.project_set`` and is explicitly a separate step.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Iterator


@dataclass(frozen=True)
class ConceptSet:
    ids: frozenset[str]

    def __init__(self, ids: Iterable[str] = ()) -> None:
        object.__setattr__(self, "ids", frozenset(str(x) for x in ids))

    # -- container protocol ----------------------------------------------
    def __iter__(self) -> Iterator[str]:
        return iter(self.ids)

    def __len__(self) -> int:
        return len(self.ids)

    def __contains__(self, item: str) -> bool:
        return item in self.ids

    def __bool__(self) -> bool:
        return bool(self.ids)

    def __repr__(self) -> str:
        return f"ConceptSet({sorted(self.ids)!r})"

    def sorted(self) -> list[str]:
        return sorted(self.ids)

    # -- algebra ----------------------------------------------------------
    def union(self, other: "ConceptSet") -> "ConceptSet":
        return ConceptSet(self.ids | other.ids)

    def intersection(self, other: "ConceptSet") -> "ConceptSet":
        return ConceptSet(self.ids & other.ids)

    def difference(self, other: "ConceptSet") -> "ConceptSet":
        return ConceptSet(self.ids - other.ids)

    def symmetric_difference(self, other: "ConceptSet") -> "ConceptSet":
        return ConceptSet(self.ids ^ other.ids)

    def isdisjoint(self, other: "ConceptSet") -> bool:
        return self.ids.isdisjoint(other.ids)

    def issubset(self, other: "ConceptSet") -> bool:
        return self.ids <= other.ids

    def issuperset(self, other: "ConceptSet") -> bool:
        return self.ids >= other.ids

    def __or__(self, other: "ConceptSet") -> "ConceptSet":
        return self.union(other)

    def __and__(self, other: "ConceptSet") -> "ConceptSet":
        return self.intersection(other)

    def __sub__(self, other: "ConceptSet") -> "ConceptSet":
        return self.difference(other)

    def __xor__(self, other: "ConceptSet") -> "ConceptSet":
        return self.symmetric_difference(other)
