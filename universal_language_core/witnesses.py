"""Surface witnesses: the only place where text lives.

A witness is one observed surface form of one concept in one language.  The
same concept may have several witnesses per language (synonyms, variants,
regional spellings) and several sources (seed list, CLDR, Wikidata).

Lookup is deliberately conservative: if a surface maps to more than one
concept, ``resolve_one`` abstains instead of guessing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

from .identity import normalize_surface


@dataclass(frozen=True)
class Witness:
    concept_id: str
    lang: str
    surface: str
    source: str = "unknown"
    confidence: float = 1.0
    note: str = ""

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "lang": self.lang,
            "surface": self.surface,
            "source": self.source,
        }
        if self.confidence != 1.0:
            out["confidence"] = round(float(self.confidence), 4)
        if self.note:
            out["note"] = self.note
        return out


class WitnessTable:
    """Concept <-> surface index.

    Kept intentionally simple: data sizes here are thousands of entries, not
    billions.  A single mutable list plus a derived lookup index is easier to
    audit than an elaborate inverted index.
    """

    def __init__(self) -> None:
        self._witnesses: list[Witness] = []
        self._seen: set[tuple[str, str, str, str]] = set()
        self._index: dict[tuple[str, str], set[str]] = {}
        self._confidence: dict[tuple[str, str], dict[str, float]] = {}
        self._by_concept: dict[str, list[Witness]] = {}
        self._dirty = False

    # -- mutation ---------------------------------------------------------
    def add(self, witness: Witness) -> bool:
        key = (
            witness.concept_id,
            witness.lang,
            normalize_surface(witness.surface),
            witness.source,
        )
        if key in self._seen:
            return False
        if not witness.surface or not witness.surface.strip():
            return False
        self._seen.add(key)
        self._witnesses.append(witness)
        self._by_concept.setdefault(witness.concept_id, []).append(witness)
        self._index.setdefault(
            (witness.lang, normalize_surface(witness.surface)), set()
        ).add(witness.concept_id)
        conf_key = (witness.lang, normalize_surface(witness.surface))
        per_concept = self._confidence.setdefault(conf_key, {})
        per_concept[witness.concept_id] = max(
            per_concept.get(witness.concept_id, 0.0), float(witness.confidence)
        )
        return True

    def extend(self, witnesses: Iterable[Witness]) -> int:
        return sum(1 for w in witnesses if self.add(w))

    def remove_concept(self, concept_id: str) -> int:
        before = len(self._witnesses)
        self._witnesses = [w for w in self._witnesses if w.concept_id != concept_id]
        self._rebuild()
        return before - len(self._witnesses)

    def remove_witness(self, concept_id: str, lang: str, surface: str) -> bool:
        norm = normalize_surface(surface)
        before = len(self._witnesses)
        self._witnesses = [
            w
            for w in self._witnesses
            if not (
                w.concept_id == concept_id
                and w.lang == lang
                and normalize_surface(w.surface) == norm
            )
        ]
        if len(self._witnesses) == before:
            return False
        self._rebuild()
        return True

    def _rebuild(self) -> None:
        self._seen = set()
        self._index = {}
        self._confidence = {}
        self._by_concept = {}
        for w in self._witnesses:
            self._seen.add(
                (w.concept_id, w.lang, normalize_surface(w.surface), w.source)
            )
            self._by_concept.setdefault(w.concept_id, []).append(w)
            key = (w.lang, normalize_surface(w.surface))
            self._index.setdefault(key, set()).add(w.concept_id)
            per_concept = self._confidence.setdefault(key, {})
            per_concept[w.concept_id] = max(
                per_concept.get(w.concept_id, 0.0), float(w.confidence)
            )
        self._dirty = False

    # -- lookup -----------------------------------------------------------
    def resolve(
        self, lang: str, surface: str, min_confidence: float = 0.0
    ) -> tuple[str, ...]:
        """Concept ids for a surface in one language.

        ``min_confidence`` filters low-confidence evidence such as Wikidata
        aliases; the default keeps every witness so callers can audit what the
        table actually contains.
        """
        key = (lang, normalize_surface(surface))
        ids = self._index.get(key, ())
        if min_confidence <= 0.0:
            return tuple(sorted(ids))
        conf = self._confidence.get(key, {})
        return tuple(sorted(cid for cid in ids if conf.get(cid, 0.0) >= min_confidence))

    def resolve_one(self, lang: str, surface: str, min_confidence: float = 0.0) -> str | None:
        hits = self.resolve(lang, surface, min_confidence=min_confidence)
        return hits[0] if len(hits) == 1 else None

    def project(self, concept_id: str, lang: str) -> tuple[str, ...]:
        rows = [w.surface for w in self._by_concept.get(concept_id, ()) if w.lang == lang]
        # stable unique order
        seen: set[str] = set()
        out = []
        for surface in rows:
            if surface not in seen:
                seen.add(surface)
                out.append(surface)
        return tuple(out)

    def project_one(self, concept_id: str, lang: str) -> str | None:
        forms = self.project(concept_id, lang)
        return forms[0] if forms else None

    def witnesses(
        self,
        concept_id: str | None = None,
        lang: str | None = None,
        source: str | None = None,
    ) -> list[Witness]:
        rows = self._witnesses
        if concept_id is not None:
            rows = [w for w in rows if w.concept_id == concept_id]
        if lang is not None:
            rows = [w for w in rows if w.lang == lang]
        if source is not None:
            rows = [w for w in rows if w.source == source]
        return list(rows)

    def concept_ids(self) -> tuple[str, ...]:
        return tuple(sorted(self._by_concept))

    def languages(self) -> tuple[str, ...]:
        return tuple(sorted({w.lang for w in self._witnesses}))

    def sources(self) -> tuple[str, ...]:
        return tuple(sorted({w.source for w in self._witnesses}))

    def __len__(self) -> int:
        return len(self._witnesses)

    # -- diagnostics ------------------------------------------------------
    def ambiguities(self, min_confidence: float = 0.0) -> list[dict[str, Any]]:
        """Surfaces that resolve to more than one concept in the same language."""
        rows = []
        for (lang, surface), ids in sorted(self._index.items()):
            if min_confidence > 0.0:
                conf = self._confidence.get((lang, surface), {})
                ids = {cid for cid in ids if conf.get(cid, 0.0) >= min_confidence}
            if len(ids) > 1:
                rows.append(
                    {
                        "lang": lang,
                        "surface": surface,
                        "concept_ids": sorted(ids),
                    }
                )
        return rows

    def duplicates(self) -> list[dict[str, Any]]:
        """Same surface claimed by the same concept from several sources."""
        grouped: dict[tuple[str, str], list[str]] = {}
        for w in self._witnesses:
            grouped.setdefault((w.concept_id, w.lang), []).append(w.source)
        return [
            {"concept_id": cid, "lang": lang, "sources": sorted(set(sources))}
            for (cid, lang), sources in sorted(grouped.items())
            if len(set(sources)) > 1
        ]

    def to_dict(self) -> list[dict[str, Any]]:
        return [w.to_dict() for w in self._witnesses]
