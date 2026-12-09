"""Canonical identity and script-agnostic surface handling.

Design rules
------------
1. A concept id is opaque and language-free.  It is never derived from a
   surface string, a hash of text, or a language name.
2. Surface normalisation is only for *lookup*.  The original surface is kept
   verbatim so it can be projected back without translation.
3. ``surface_units`` must be lossless for every script we claim to support.
   In particular Indic spacing combining marks (Unicode category ``Mc``) must
   stay attached to their base character, otherwise ``तीन`` degrades to ``तन``.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from typing import Any


# ``Mn`` = non-spacing mark, ``Mc`` = spacing combining mark, ``Me`` = enclosing.
_COMBINING = frozenset({"Mn", "Mc", "Me"})
_JOINERS = frozenset({"\u200d"})  # zero-width joiner


def normalize_surface(text: Any) -> str:
    """Normalise a surface for lookup only.

    We use NFC (not NFKC) so that compatibility characters keep their meaning,
    then case-fold and collapse whitespace.  This is intentionally lossy for
    lookup and is never used for projection.
    """
    if text is None:
        return ""
    value = unicodedata.normalize("NFC", str(text)).strip().casefold()
    return " ".join(value.split())


def surface_units(text: Any) -> list[str]:
    """Split text into script-agnostic addressable units.

    A unit is a base character plus any following combining marks / joiners.
    This is not full grapheme clustering; it is the smallest unit we need to
    address a surface without losing marks.
    """
    if text is None:
        return []
    units: list[str] = []
    join_next = False
    for ch in str(text):
        joined = join_next or unicodedata.combining(ch) or unicodedata.category(ch) in _COMBINING
        if units and joined:
            units[-1] += ch
        else:
            units.append(ch)
        join_next = ch in _JOINERS or (units and units[-1].endswith(tuple(_JOINERS)))
    return units


def is_lossless(text: Any) -> bool:
    """True when ``surface_units`` can reconstruct the input exactly."""
    value = "" if text is None else str(text)
    return "".join(surface_units(value)) == value


def normalized_coordinates(text: str):
    """Map lookup characters back to complete original surface units.

    A normalization that composes across our units stays unresolved. No
    estimated offsets are returned in that case.
    """
    chars, bounds, pending, offset = [], [], None, 0
    for unit in surface_units(text):
        start, end = offset, offset + len(unit)
        offset = end
        for char in unicodedata.normalize('NFC', unit).casefold():
            if char.isspace():
                if chars:pending = (pending[0] if pending else start, end)
                continue
            if pending:
                chars.append(' ');bounds.append(pending);pending = None
            chars.append(char);bounds.append((start,end))
    normalized = ''.join(chars)
    return (normalized,bounds) if normalized == normalize_surface(text) else (None,[])


def concept_key(source: str, *parts: Any) -> str:
    """Build a stable source-scoped concept id.

    Examples::

        concept_key("seed", "color", "blue")      -> "seed:color:blue"
        concept_key("cldr", "month", 1)           -> "cldr:month:1"
        concept_key("wd", "Q1088")                -> "wd:Q1088"
    """
    clean = [str(p) for p in parts if p is not None and str(p) != ""]
    if not clean:
        raise ValueError("concept_key requires at least one part")
    return ":".join([source, *clean])


@dataclass(frozen=True)
class Concept:
    """One canonical concept.

    ``id`` is the only identity used by the algebra.  ``label`` is a display
    convenience (English when available) and never participates in matching.
    ``ordinal`` is the position inside an ordered family (numbers, months,
    weekdays); ``None`` means the family is unordered.
    """

    id: str
    family: str
    label: str = ""
    ordinal: int | None = None
    external_ids: dict[str, str] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {
            "id": self.id,
            "family": self.family,
            "label": self.label,
        }
        if self.ordinal is not None:
            out["ordinal"] = self.ordinal
        if self.external_ids:
            out["external_ids"] = dict(self.external_ids)
        return out

    @classmethod
    def from_dict(cls, doc: dict[str, Any]) -> "Concept":
        return cls(
            id=str(doc["id"]),
            family=str(doc.get("family") or "default"),
            label=str(doc.get("label") or ""),
            ordinal=None if doc.get("ordinal") is None else int(doc["ordinal"]),
            external_ids=dict(doc.get("external_ids") or {}),
        )
