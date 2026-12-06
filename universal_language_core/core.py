"""Language-invariant concept core.

The core owns three things and nothing else:

* ``concepts``  — canonical ids, families, order;
* ``table``     — surface witnesses (the only text);
* ``families``  — explicit order/cyclic metadata for successor relations.

Every operation below is defined on concept ids.  Projection to a language is
a rendering step and is never used to decide *which* concept is present.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Iterable

from .algebra import ConceptSet
from .identity import Concept, concept_key, is_lossless, normalize_surface, surface_units
from .witnesses import Witness, WitnessTable

PROTOCOL = "langcore-v1"

_CJK_RANGES = (
    (0x3040, 0x30FF),   # Hiragana / Katakana
    (0x3400, 0x4DBF),   # CJK Extension A
    (0x4E00, 0x9FFF),   # CJK Unified
    (0xAC00, 0xD7AF),   # Hangul syllables
    (0xF900, 0xFAFF),   # CJK compatibility ideographs
    (0x20000, 0x2FA1F), # CJK Extension B+
)

_HAN_RANGES = (
    (0x3400, 0x4DBF),
    (0x4E00, 0x9FFF),
    (0xF900, 0xFAFF),
    (0x20000, 0x2FA1F),
)


def _in_ranges(ch: str, ranges: tuple[tuple[int, int], ...]) -> bool:
    # Guard the empty string: callers pass the character before/after a match,
    # which is "" at a text boundary.
    if len(ch) != 1:
        return False
    code = ord(ch)
    return any(lo <= code <= hi for lo, hi in ranges)


def _is_cjk(ch: str) -> bool:
    return _in_ranges(ch, _CJK_RANGES)


def _is_han(ch: str) -> bool:
    return _in_ranges(ch, _HAN_RANGES)


def _needs_word_boundary(surface: str) -> bool:
    # CJK / kana / hangul are written without spaces; a substring is a valid
    # mention.  Everything else gets an alphanumeric boundary check so that
    # "red" does not match inside "bored".
    return not any(_is_cjk(ch) for ch in surface)


@dataclass(frozen=True)
class FamilySpec:
    name: str
    order: tuple[str, ...] = ()
    cyclic: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "order": list(self.order),
            "cyclic": bool(self.cyclic),
        }

    @classmethod
    def from_dict(cls, name: str, doc: dict[str, Any] | None) -> "FamilySpec":
        doc = doc or {}
        return cls(
            name=name,
            order=tuple(str(x) for x in doc.get("order", ())),
            cyclic=bool(doc.get("cyclic", False)),
        )


@dataclass(frozen=True)
class Mention:
    surface: str
    start: int
    end: int
    concept_ids: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "surface": self.surface,
            "start": self.start,
            "end": self.end,
            "concept_ids": list(self.concept_ids),
        }


@dataclass(frozen=True)
class TextResolution:
    language: str
    text: str
    mentions: tuple[Mention, ...]
    concept_ids: tuple[str, ...]
    ambiguous: tuple[Mention, ...]
    covered: int
    total: int
    weak: tuple[Mention, ...] = ()
    weak_concept_ids: tuple[str, ...] = ()

    @property
    def coverage(self) -> float:
        return 0.0 if self.total == 0 else self.covered / self.total

    def to_dict(self) -> dict[str, Any]:
        return {
            "language": self.language,
            "text": self.text,
            "mentions": [m.to_dict() for m in self.mentions],
            "concept_ids": list(self.concept_ids),
            "ambiguous": [m.to_dict() for m in self.ambiguous],
            "weak_mentions": [m.to_dict() for m in self.weak],
            "weak_concept_ids": list(self.weak_concept_ids),
            "covered_units": self.covered,
            "total_units": self.total,
            "coverage": round(self.coverage, 4),
        }


@dataclass
class LanguageCore:
    concepts: dict[str, Concept] = field(default_factory=dict)
    table: WitnessTable = field(default_factory=WitnessTable)
    families: dict[str, FamilySpec] = field(default_factory=dict)
    languages: tuple[str, ...] = ()
    sources: dict[str, dict[str, Any]] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    built_at: str = ""

    # ------------------------------------------------------------------
    # construction / serialisation
    # ------------------------------------------------------------------
    @classmethod
    def from_dict(cls, doc: dict[str, Any]) -> "LanguageCore":
        if not isinstance(doc, dict):
            raise ValueError("language core document must be an object")
        protocol = doc.get("protocol", PROTOCOL)
        if protocol != PROTOCOL:
            raise ValueError(f"unsupported language core protocol: {protocol!r}")

        core = cls(
            languages=tuple(str(x) for x in doc.get("languages", ())),
            sources=dict(doc.get("sources") or {}),
            notes=[str(x) for x in doc.get("notes", ())],
            built_at=str(doc.get("built_at") or ""),
        )

        flat = doc.get("witnesses")
        flat_witnesses: list[Witness] = []
        if isinstance(flat, list):
            for row in flat:
                flat_witnesses.append(
                    Witness(
                        concept_id=str(row["concept_id"]),
                        lang=str(row["lang"]),
                        surface=str(row["surface"]),
                        source=str(row.get("source") or "unknown"),
                        confidence=float(row.get("confidence", 1.0)),
                        note=str(row.get("note") or ""),
                    )
                )

        for row in doc.get("concepts", ()):
            concept = Concept.from_dict(row)
            core.concepts[concept.id] = concept
            for w in row.get("witnesses", ()):
                core.table.add(
                    Witness(
                        concept_id=concept.id,
                        lang=str(w["lang"]),
                        surface=str(w["surface"]),
                        source=str(w.get("source") or "unknown"),
                        confidence=float(w.get("confidence", 1.0)),
                        note=str(w.get("note") or ""),
                    )
                )
        core.table.extend(flat_witnesses)

        for name, spec in (doc.get("families") or {}).items():
            core.families[str(name)] = FamilySpec.from_dict(str(name), spec)

        # Fill in missing family order from explicit ordinals.
        by_family: dict[str, list[Concept]] = {}
        for concept in core.concepts.values():
            by_family.setdefault(concept.family, []).append(concept)
        for name, members in by_family.items():
            spec = core.families.setdefault(name, FamilySpec(name=name))
            if not spec.order:
                ordered = sorted(
                    (c for c in members if c.ordinal is not None),
                    key=lambda c: int(c.ordinal),
                )
                core.families[name] = FamilySpec(
                    name=name,
                    order=tuple(c.id for c in ordered),
                    cyclic=spec.cyclic,
                )

        if not core.languages:
            core.languages = core.table.languages()
        return core

    def to_dict(self) -> dict[str, Any]:
        concepts: list[dict[str, Any]] = []
        for concept in sorted(self.concepts.values(), key=lambda c: (c.family, c.id)):
            rows = sorted(
                self.table.witnesses(concept_id=concept.id),
                key=lambda w: (w.lang, w.source, w.surface),
            )
            item = concept.to_dict()
            item["witnesses"] = [w.to_dict() for w in rows]
            concepts.append(item)
        return {
            "protocol": PROTOCOL,
            "built_at": self.built_at,
            "languages": list(self.languages),
            "concepts": concepts,
            "families": {
                name: spec.to_dict() for name, spec in sorted(self.families.items())
            },
            "sources": self.sources,
            "notes": self.notes,
        }

    # ------------------------------------------------------------------
    # help
    # ------------------------------------------------------------------
    def add_concept(self, concept: Concept) -> None:
        self.concepts[concept.id] = concept

    def add_witness(self, witness: Witness) -> bool:
        if witness.concept_id not in self.concepts:
            raise KeyError(f"unknown concept: {witness.concept_id}")
        return self.table.add(witness)

    def set_family(self, name: str, order: Iterable[str], cyclic: bool = False) -> None:
        self.families[name] = FamilySpec(
            name=name, order=tuple(order), cyclic=bool(cyclic)
        )

    # ------------------------------------------------------------------
    # resolve / project
    # ------------------------------------------------------------------
    def resolve(self, lang: str, surface: str) -> ConceptSet:
        return ConceptSet(self.table.resolve(lang, surface))

    def resolve_one(self, lang: str, surface: str) -> str | None:
        """Return the unique concept id, or ``None`` on miss/ambiguity."""
        return self.table.resolve_one(lang, surface)

    def project(self, concept_id: str, lang: str) -> tuple[str, ...]:
        return self.table.project(concept_id, lang)

    def project_one(self, concept_id: str, lang: str) -> str | None:
        return self.table.project_one(concept_id, lang)

    def project_set(self, ids: Iterable[str], lang: str) -> dict[str, tuple[str, ...]]:
        return {cid: self.project(cid, lang) for cid in sorted(set(ids))}

    def members(self, family: str) -> ConceptSet:
        return ConceptSet(c.id for c in self.concepts.values() if c.family == family)

    def concept(self, concept_id: str) -> Concept | None:
        return self.concepts.get(concept_id)

    # ------------------------------------------------------------------
    # successor / predecessor
    # ------------------------------------------------------------------
    def successor(self, concept_id: str) -> str | None:
        concept = self.concepts.get(concept_id)
        if concept is None:
            return None
        spec = self.families.get(concept.family)
        if spec is None or not spec.order:
            return None
        try:
            idx = spec.order.index(concept_id)
        except ValueError:
            return None
        nxt = idx + 1
        if nxt >= len(spec.order):
            if not spec.cyclic:
                return None
            nxt = 0
        return spec.order[nxt]

    def predecessor(self, concept_id: str) -> str | None:
        concept = self.concepts.get(concept_id)
        if concept is None:
            return None
        spec = self.families.get(concept.family)
        if spec is None or not spec.order:
            return None
        try:
            idx = spec.order.index(concept_id)
        except ValueError:
            return None
        prev = idx - 1
        if prev < 0:
            if not spec.cyclic:
                return None
            prev = len(spec.order) - 1
        return spec.order[prev]

    # ------------------------------------------------------------------
    # set algebra (ids only)
    # ------------------------------------------------------------------
    @staticmethod
    def union(a: ConceptSet, b: ConceptSet) -> ConceptSet:
        return a.union(b)

    @staticmethod
    def intersection(a: ConceptSet, b: ConceptSet) -> ConceptSet:
        return a.intersection(b)

    @staticmethod
    def difference(a: ConceptSet, b: ConceptSet) -> ConceptSet:
        return a.difference(b)

    def count(self, ids: ConceptSet | Iterable[str] | str | None = None) -> int:
        if ids is None:
            return len(self.concepts)
        if isinstance(ids, str):
            # A single id is one element, not an iterable of characters.
            return 1
        return len(set(ids))

    # ------------------------------------------------------------------
    # deletion (with snapshot for restore)
    # ------------------------------------------------------------------
    def delete_concept(self, concept_id: str) -> dict[str, Any] | None:
        """Remove a concept and all its witnesses.  Returns a restore snapshot."""
        concept = self.concepts.get(concept_id)
        if concept is None:
            return None
        rows = self.table.witnesses(concept_id=concept_id)
        snapshot = {
            "concept": concept.to_dict(),
            "witnesses": [w.to_dict() for w in rows],
        }
        del self.concepts[concept_id]
        self.table.remove_concept(concept_id)
        for name, spec in list(self.families.items()):
            if concept_id in spec.order:
                self.families[name] = FamilySpec(
                    name=name,
                    order=tuple(x for x in spec.order if x != concept_id),
                    cyclic=spec.cyclic,
                )
        return snapshot

    def restore(self, snapshot: dict[str, Any]) -> None:
        self.add_concept(Concept.from_dict(snapshot["concept"]))
        for w in snapshot.get("witnesses", ()):
            self.table.add(
                Witness(
                    concept_id=str(w.get("concept_id") or snapshot["concept"]["id"]),
                    lang=str(w["lang"]),
                    surface=str(w["surface"]),
                    source=str(w.get("source") or "unknown"),
                    confidence=float(w.get("confidence", 1.0)),
                    note=str(w.get("note") or ""),
                )
            )
        spec = self.families.get(self.concepts[snapshot["concept"]["id"]].family)
        if spec is not None and snapshot["concept"].get("ordinal") is not None:
            # Rebuild order from ordinals when the deleted item is restored.
            members = sorted(
                (
                    c
                    for c in self.concepts.values()
                    if c.family == spec.name and c.ordinal is not None
                ),
                key=lambda c: int(c.ordinal),
            )
            self.families[spec.name] = FamilySpec(
                name=spec.name,
                order=tuple(c.id for c in members),
                cyclic=spec.cyclic,
            )

    def delete_witness(self, concept_id: str, lang: str, surface: str) -> bool:
        return self.table.remove_witness(concept_id, lang, surface)

    # ------------------------------------------------------------------
    # text scanning (bounded, deterministic; no model)
    # ------------------------------------------------------------------
    def scan(
        self,
        lang: str,
        text: str,
        *,
        allow_single_han: bool = False,
    ) -> TextResolution:
        """Find surface witnesses in text.

        This is a deterministic longest-match scan, not a language model.  For
        scripts written without spaces (Han) a single character is only a
        *strong* match when it is not embedded in a longer Han compound.  Weak
        matches are reported separately so an adapter can use them as hints
        without letting them authorise an answer.
        """
        norm = normalize_surface(text)
        index: dict[str, tuple[str, ...]] = {}
        for w in self.table.witnesses(lang=lang):
            key = normalize_surface(w.surface)
            if key:
                index.setdefault(key, ())
                index[key] = tuple(sorted(set(index[key]) | {w.concept_id}))

        occupied = [False] * len(norm)
        mentions: list[Mention] = []
        weak: list[Mention] = []
        for surface in sorted(index, key=len, reverse=True):
            if not surface:
                continue
            boundary = _needs_word_boundary(surface)
            single_han = len(surface) == 1 and _is_han(surface)
            start = 0
            while True:
                pos = norm.find(surface, start)
                if pos < 0:
                    break
                end = pos + len(surface)
                before_ok = (not boundary) or pos == 0 or not norm[pos - 1].isalnum()
                after_ok = (not boundary) or end == len(norm) or not norm[end].isalnum()
                free = not any(occupied[pos:end])
                if before_ok and after_ok and free:
                    mention = Mention(
                        surface=surface,
                        start=pos,
                        end=end,
                        concept_ids=index[surface],
                    )
                    is_weak = False
                    if single_han and not allow_single_han and len(norm) > 1:
                        left = norm[pos - 1] if pos > 0 else ""
                        right = norm[end] if end < len(norm) else ""
                        # A single Han character inside another Han character is
                        # most likely part of a compound (天空 contains 天).
                        is_weak = _is_han(left) or _is_han(right)
                    (weak if is_weak else mentions).append(mention)
                    for i in range(pos, end):
                        occupied[i] = True
                start = pos + 1

        mentions.sort(key=lambda m: (m.start, -(m.end - m.start)))
        weak.sort(key=lambda m: (m.start, -(m.end - m.start)))
        ids = tuple(sorted({cid for m in mentions for cid in m.concept_ids}))
        weak_ids = tuple(
            sorted(
                {cid for m in weak for cid in m.concept_ids}
                - set(ids)
            )
        )
        ambiguous = tuple(m for m in mentions if len(m.concept_ids) > 1)
        return TextResolution(
            language=lang,
            text=text,
            mentions=tuple(mentions),
            concept_ids=ids,
            ambiguous=ambiguous,
            covered=sum(m.end - m.start for m in mentions),
            total=len(norm),
            weak=tuple(weak),
            weak_concept_ids=weak_ids,
        )

    # ------------------------------------------------------------------
    # diagnostics
    # ------------------------------------------------------------------
    def coverage(self) -> dict[str, Any]:
        total = len(self.concepts)
        families = sorted({c.family for c in self.concepts.values()})
        out: dict[str, Any] = {}
        for lang in self.languages:
            langs_witnessed = {
                w.concept_id for w in self.table.witnesses(lang=lang)
            }
            per_family: dict[str, Any] = {}
            for fam in families:
                fam_ids = {c.id for c in self.concepts.values() if c.family == fam}
                hit = len(fam_ids & langs_witnessed)
                per_family[fam] = {
                    "covered": hit,
                    "total": len(fam_ids),
                    "ratio": round(hit / len(fam_ids), 4) if fam_ids else None,
                }
            out[lang] = {
                "covered": len(langs_witnessed & set(self.concepts)),
                "total": total,
                "ratio": round(len(langs_witnessed & set(self.concepts)) / total, 4)
                if total
                else None,
                "families": per_family,
            }
        return out

    def stats(self) -> dict[str, Any]:
        families: dict[str, Any] = {}
        for name in sorted({c.family for c in self.concepts.values()}):
            ids = [c.id for c in self.concepts.values() if c.family == name]
            langs = {
                w.lang for w in self.table.witnesses() if w.concept_id in set(ids)
            }
            families[name] = {
                "concepts": len(ids),
                "ordered": bool(self.families.get(name) and self.families[name].order),
                "cyclic": bool(self.families.get(name) and self.families[name].cyclic),
                "languages": len(langs),
                "witnesses": sum(
                    len(self.table.witnesses(concept_id=cid)) for cid in ids
                ),
            }
        return {
            "protocol": PROTOCOL,
            "built_at": self.built_at,
            "languages": list(self.languages),
            "concepts": len(self.concepts),
            "witnesses": len(self.table),
            "sources": list(self.table.sources()),
            "families": families,
            "coverage": self.coverage(),
            "ambiguities": self.table.ambiguities(),
        }

    def audit_agreement(self) -> dict[str, Any]:
        """Cross-source agreement.

        This is the independent-verifier seam: the pure algebra cannot tell a
        wrong-but-consistent witness from a correct one.  Comparing witnesses
        from independent sources can.
        """
        multi = 0
        same = 0
        synonym = 0
        conflicts: list[dict[str, Any]] = []
        details: list[dict[str, Any]] = []
        by_concept_lang: dict[tuple[str, str], list[Witness]] = {}
        for w in self.table.witnesses():
            by_concept_lang.setdefault((w.concept_id, w.lang), []).append(w)

        for (cid, lang), rows in sorted(by_concept_lang.items()):
            sources = {w.source for w in rows}
            if len(sources) < 2:
                continue
            multi += 1
            by_source: dict[str, set[str]] = {}
            for w in rows:
                by_source.setdefault(w.source, set()).add(normalize_surface(w.surface))
            values = list(by_source.values())
            if all(v == values[0] for v in values):
                same += 1
                kind = "same_surface"
            else:
                synonym += 1
                kind = "synonym_or_variant"
            # A real conflict is a witness that resolves to another concept.
            for w in rows:
                hits = self.table.resolve(w.lang, w.surface)
                if cid not in hits:
                    conflicts.append(
                        {
                            "concept_id": cid,
                            "lang": lang,
                            "surface": w.surface,
                            "source": w.source,
                            "resolves_to": list(hits),
                        }
                    )
            details.append(
                {
                    "concept_id": cid,
                    "lang": lang,
                    "kind": kind,
                    "sources": sorted(sources),
                }
            )

        return {
            "concepts_with_multiple_sources": multi,
            "same_surface": same,
            "synonym_or_variant": synonym,
            "conflicts": conflicts,
            "details": details[:200],
        }

    def verify_external(self, rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
        """Check an external mapping against the core.

        Each row is ``{"concept_id", "lang", "surface"}``.  Used by the LLM
        nominator path: the model proposes, this verifies, the core authorises.
        """
        ok = 0
        bad: list[dict[str, Any]] = []
        for row in rows:
            cid = str(row.get("concept_id"))
            lang = str(row.get("lang"))
            surface = str(row.get("surface"))
            hits = self.resolve(lang, surface)
            if cid in hits:
                ok += 1
            else:
                bad.append(
                    {
                        "concept_id": cid,
                        "lang": lang,
                        "surface": surface,
                        "resolves_to": list(hits),
                    }
                )
        total = ok + len(bad)
        return {
            "checked": total,
            "accepted": ok,
            "rejected": len(bad),
            "accuracy": round(ok / total, 4) if total else None,
            "rejected_rows": bad[:200],
        }

    def surface_lossless(self, lang: str | None = None) -> dict[str, Any]:
        rows = self.table.witnesses(lang=lang)
        bad = [
            {"lang": w.lang, "surface": w.surface, "concept_id": w.concept_id}
            for w in rows
            if not is_lossless(w.surface)
        ]
        return {
            "language": lang,
            "checked": len(rows),
            "lossless": len(rows) - len(bad),
            "lossy": len(bad),
            "lossy_examples": bad[:20],
        }
