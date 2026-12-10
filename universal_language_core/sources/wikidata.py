"""Wikidata source.

Wikidata is used for two things only:

1. independent labels for concepts that CLDR/seed already define (months,
   weekdays, colours) — this is the cross-source verifier seam;
2. a small set of basic concepts (water, fire, dog, ...) that have no CLDR key.

Resolution is by English Wikipedia title, which is much less noisy than free
text search.  Every fetched entity is cached; a 429 or missing title is
recorded as ``blocked`` / ``unresolved`` and never invented.
"""

from __future__ import annotations

import calendar
import hashlib
from pathlib import Path
from typing import Any

from ..identity import Concept, concept_key
from ..witnesses import Witness
from . import BuildResult, fetch_json

WIKIDATA_API = "https://www.wikidata.org/w/api.php"
BATCH = 50

DEFAULT_LANGUAGES = (
    "en",
    "zh",
    "ja",
    "de",
    "fr",
    "es",
    "ru",
    "ar",
    "ko",
    "hi",
    "pt",
    "it",
    "nl",
    "pl",
    "tr",
    "sv",
    "da",
    "fi",
    "el",
    "he",
    "fa",
    "ur",
    "th",
    "vi",
    "id",
    "ms",
    "cs",
    "ro",
    "hu",
    "uk",
)

MONTH_TITLES = tuple(calendar.month_name[1:])
WEEKDAY_TITLES = (
    "Sunday",
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
)

COLOR_TITLES = (
    "Red",
    "Blue",
    "Green",
    "Yellow",
    "Black",
    "White",
    "Orange (colour)",
    "Purple",
    "Pink",
    "Brown",
)

BASIC_TITLES = (
    "Water",
    "Fire",
    "Dog",
    "Cat",
    "Apple",
    "Bread",
    "Sun",
    "Moon",
    "Tree",
    "River",
    "Mountain",
    "Human",
    "Stone",
    "Gold",
    "Silver",
    "Iron",
    "Salt",
    "Milk",
    "Rice",
    "Wheat",
    "Fish",
    "Bird",
    "Horse",
    "Cow",
    "Sheep",
    "Rain",
    "Snow",
    "Wind",
    "Cloud",
    "Star",
    "Earth",
    "Sea",
    "Forest",
    "Flower",
    "Leaf",
    "Seed",
    "Honey",
    "Tea",
    "Coffee",
    "Wine",
)

ALL_TITLES = MONTH_TITLES + WEEKDAY_TITLES + COLOR_TITLES + BASIC_TITLES

_ZH_PREF = ("zh-hans", "zh-cn", "zh", "zh-tw")
_PT_PREF = ("pt", "pt-br")


def _pref(lang: str) -> tuple[str, ...]:
    if lang == "zh":
        return _ZH_PREF
    if lang == "pt":
        return _PT_PREF
    return (lang,)


def _label(entity: dict[str, Any], lang: str) -> str | None:
    labels = entity.get("labels") or {}
    for code in _pref(lang):
        row = labels.get(code)
        if isinstance(row, dict):
            value = row.get("value")
            if isinstance(value, str) and value.strip():
                return value.strip()
    return None


def _description(entity: dict[str, Any]) -> str:
    row = (entity.get("descriptions") or {}).get("en")
    if isinstance(row, dict):
        return str(row.get("value") or "")
    return ""


def _cache_key(titles: tuple[str, ...], languages: tuple[str, ...]) -> str:
    raw = "\n".join(titles) + "\n--\n" + "|".join(languages)
    return hashlib.sha1(raw.encode("utf-8")).hexdigest()[:16]


def _fetch_batch(
    titles: tuple[str, ...],
    languages: tuple[str, ...],
    *,
    cache_dir: Path,
    offline: bool,
) -> dict[str, Any]:
    params = {
        "action": "wbgetentities",
        "sites": "enwiki",
        "titles": "|".join(titles),
        "props": "labels|descriptions|sitelinks",
        "sitefilter": "enwiki",
        "languages": "|".join(languages),
        "format": "json",
    }
    from urllib.parse import urlencode

    url = WIKIDATA_API + "?" + urlencode(params)
    name = _cache_key(titles, languages)
    return fetch_json(
        url,
        Path(cache_dir) / "entities" / f"{name}.json",
        offline=offline,
        timeout=120,
        retries=3,
        backoff=15.0,
    )


def _entity_by_title(title: str, entities: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
    target = title.casefold()
    for qid, entity in entities.items():
        sitelink = (entity.get("sitelinks") or {}).get("enwiki") or {}
        if str(sitelink.get("title") or "").casefold() == target:
            return qid, entity
    for qid, entity in entities.items():
        en = _label(entity, "en")
        if en and en.casefold() == target:
            return qid, entity
    return None


def load_wikidata(
    languages: tuple[str, ...] = DEFAULT_LANGUAGES,
    *,
    cache_dir: Path,
    offline: bool = False,
) -> BuildResult:
    result = BuildResult(
        meta={
            "wikidata": {
                "api": WIKIDATA_API,
                "license": "CC0 1.0",
                "method": "wbgetentities by enwiki title; exact title/label match",
                "titles": list(ALL_TITLES),
            }
        }
    )
    languages = tuple(languages)
    requested = tuple(dict.fromkeys(languages + ("en",)))

    titles = ALL_TITLES
    batches = [titles[i : i + BATCH] for i in range(0, len(titles), BATCH)]
    found: dict[str, tuple[str, dict[str, Any]]] = {}
    for batch in batches:
        try:
            doc = _fetch_batch(batch, requested, cache_dir=cache_dir, offline=offline)
        except Exception as exc:  # noqa: BLE001
            result.meta["wikidata"]["blocked"] = f"{type(exc).__name__}: {exc}"
            result.warnings.append(f"wikidata batch blocked: {type(exc).__name__}: {exc}")
            continue
        entities = {
            qid: ent
            for qid, ent in (doc.get("entities") or {}).items()
            if not str(qid).startswith("-") and isinstance(ent, dict)
        }
        for title in batch:
            hit = _entity_by_title(title, entities)
            if hit is None:
                result.unresolved.append({"source": "wikidata", "title": title, "reason": "not found"})
                continue
            found[title] = hit

    if not found:
        result.meta["wikidata"]["resolved"] = 0
        return result

    # --- months -------------------------------------------------------
    for ordinal, title in enumerate(MONTH_TITLES, start=1):
        hit = found.get(title)
        if hit is None:
            continue
        qid, entity = hit
        cid = concept_key("cldr", "month", ordinal)
        result.concepts.append(
            Concept(
                id=cid,
                family="months",
                label=_label(entity, "en") or title,
                ordinal=ordinal,
                external_ids={"wikidata": qid, "cldr": str(ordinal)},
            )
        )
        _add_labels(result, cid, entity, languages, "wikidata")

    # --- weekdays -----------------------------------------------------
    for ordinal, title in enumerate(WEEKDAY_TITLES):
        hit = found.get(title)
        if hit is None:
            continue
        qid, entity = hit
        cid = concept_key("cldr", "weekday", ordinal)
        result.concepts.append(
            Concept(
                id=cid,
                family="weekdays",
                label=_label(entity, "en") or title,
                ordinal=ordinal,
                external_ids={"wikidata": qid, "cldr": str(ordinal)},
            )
        )
        _add_labels(result, cid, entity, languages, "wikidata")

    # --- colours ------------------------------------------------------
    for title in COLOR_TITLES:
        hit = found.get(title)
        if hit is None:
            continue
        qid, entity = hit
        en = (_label(entity, "en") or title).casefold()
        cid = concept_key("seed", "color", en)
        result.concepts.append(
            Concept(
                id=cid,
                family="colors",
                label=_label(entity, "en") or title,
                external_ids={"wikidata": qid},
            )
        )
        _add_labels(result, cid, entity, languages, "wikidata", note=qid)

    # --- basic concepts ----------------------------------------------
    for title in BASIC_TITLES:
        hit = found.get(title)
        if hit is None:
            continue
        qid, entity = hit
        cid = concept_key("wd", qid)
        result.concepts.append(
            Concept(
                id=cid,
                family="basic",
                label=_label(entity, "en") or title,
                external_ids={"wikidata": qid},
            )
        )
        result.meta["wikidata"].setdefault("descriptions", {})[cid] = _description(entity)
        _add_labels(result, cid, entity, languages, "wikidata")

    result.meta["wikidata"]["resolved"] = len(found)
    result.meta["wikidata"]["requested"] = len(titles)
    return result


def _add_labels(
    result: BuildResult,
    cid: str,
    entity: dict[str, Any],
    languages: tuple[str, ...],
    source: str,
    note: str = "",
) -> None:
    for lang in languages:
        surface = _label(entity, lang)
        if surface:
            result.witnesses.append(
                Witness(
                    concept_id=cid,
                    lang=lang,
                    surface=surface,
                    source=source,
                    note=note,
                )
            )
