"""Bulk Wikidata labels and aliases for the expanded concept table.

This source is deliberately separate from :mod:`wikidata`:

* the original source resolves a small, hand-audited title list (months,
  weekdays, colours, 40 basic nouns);
* this source resolves a broader curated title list by English Wikipedia
  sitelink and stores every target-language label plus a bounded set of
  aliases.

Both use Wikidata's CC0 data.  A missing or blocked batch is recorded and
skipped; nothing is invented.  Aliases are witnesses with lower confidence and
an explicit note, so a consumer can tell a primary label from a synonym.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

from ..identity import Concept, concept_key, normalize_surface
from ..witnesses import Witness
from . import BuildResult, fetch_json
from .wikidata import _entity_by_title, _label, WIKIDATA_API

BATCH = 50
MAX_ALIASES_PER_LANGUAGE = 4
ALIAS_CONFIDENCE = 0.75

# Curated English Wikipedia titles.  They are content concepts with stable
# articles, not function words or adjectives whose article title would be a
# part of speech rather than a concept.  Months, weekdays, colours and the 40
# original basic nouns are intentionally absent; the original source owns them.
CONCEPT_GROUPS: dict[str, tuple[str, ...]] = {
    "body": (
        "Human body",
        "Head",
        "Face",
        "Eye",
        "Ear",
        "Nose",
        "Mouth",
        "Tooth",
        "Tongue",
        "Neck",
        "Shoulder",
        "Arm",
        "Hand",
        "Finger",
        "Chest",
        "Heart",
        "Stomach",
        "Human back",
        "Leg",
        "Foot",
        "Knee",
        "Bone",
        "Blood",
        "Skin",
        "Hair",
        "Human brain",
        "Liver",
        "Lung",
        "Kidney",
    ),
    "kinship": (
        "Mother",
        "Father",
        "Son",
        "Daughter",
        "Brother",
        "Sister",
        "Husband",
        "Wife",
        "Child",
        "Family",
        "Grandmother",
        "Grandfather",
        "Uncle",
        "Aunt",
        "Cousin",
        "Friendship",
    ),
    "animals": (
        "Dog",
        "Cat",
        "Horse",
        "Cattle",
        "Pig",
        "Sheep",
        "Goat",
        "Chicken",
        "Duck",
        "Goose",
        "Bird",
        "Fish",
        "Snake",
        "Mouse",
        "Rat",
        "Rabbit",
        "Bear",
        "Wolf",
        "Red fox",
        "Deer",
        "Lion",
        "Tiger",
        "Elephant",
        "Monkey",
        "Whale",
        "Dolphin",
        "Insect",
        "Bee",
        "Ant",
        "Spider",
        "Butterfly",
        "Frog",
        "Turtle",
        "Crab",
        "Shark",
    ),
    "nature": (
        "Sun",
        "Moon",
        "Star",
        "Sky",
        "Earth",
        "Water",
        "Fire",
        "Air",
        "Wind",
        "Rain",
        "Snow",
        "Ice",
        "Cloud",
        "Fog",
        "Thunder",
        "Lightning",
        "River",
        "Lake",
        "Sea",
        "Ocean",
        "Mountain",
        "Hill",
        "Valley",
        "Forest",
        "Tree",
        "Leaf",
        "Flower",
        "Grass",
        "Seed",
        "Root",
        "Rock (geology)",
        "Sand",
        "Soil",
        "Mud",
        "Gold",
        "Silver",
        "Iron",
        "Copper",
        "Salt",
        "Coal",
        "Petroleum",
        "Metal",
        "Wood",
    ),
    "food": (
        "Bread",
        "Rice",
        "Wheat",
        "Milk",
        "Cheese",
        "Butter",
        "Eggs as food",
        "Meat",
        "Fruit",
        "Apple",
        "Banana",
        "Orange (fruit)",
        "Grape",
        "Lemon",
        "Peach",
        "Pear",
        "Strawberry",
        "Cherry",
        "Potato",
        "Tomato",
        "Onion",
        "Garlic",
        "Carrot",
        "Cabbage",
        "Bean",
        "Pea",
        "Maize",
        "Honey",
        "Sugar",
        "Black pepper",
        "Tea",
        "Coffee",
        "Wine",
        "Beer",
        "Soup",
        "Cake",
    ),
    "time": (
        "Day",
        "Night",
        "Morning",
        "Evening",
        "Afternoon",
        "Week",
        "Month",
        "Year",
        "Hour",
        "Minute",
        "Second",
        "Season",
        "Spring (season)",
        "Summer",
        "Autumn",
        "Winter",
        "Time",
    ),
    "places": (
        "House",
        "Home",
        "School",
        "Hospital",
        "City",
        "Village",
        "Country",
        "Road",
        "Bridge",
        "Marketplace",
        "Shop",
        "Church (building)",
        "Temple",
        "Castle",
        "Tower",
        "Wall",
        "Door",
        "Window",
        "Garden",
        "Field (agriculture)",
        "Farm",
        "Factory",
        "Office",
        "Library",
        "Museum",
        "Train station",
        "Airport",
        "Port",
    ),
    "transport": (
        "Car",
        "Bus",
        "Train",
        "Bicycle",
        "Motorcycle",
        "Boat",
        "Ship",
        "Airplane",
        "Wheel",
    ),
    "technology": (
        "Computer",
        "Telephone",
        "Television",
        "Radio",
        "Camera",
        "Internet",
        "Electricity",
        "Machine",
        "Engine",
        "Tool",
        "Hammer",
        "Knife",
        "Spoon",
        "Fork",
        "Cup",
        "Plate (dishware)",
        "Bottle",
        "Box",
        "Key (lock)",
        "Light fixture",
        "Clock",
    ),
    "clothing": (
        "Shirt",
        "Trousers",
        "Dress",
        "Coat",
        "Hat",
        "Shoe",
        "Sock",
        "Glove",
        "Scarf",
        "Belt (clothing)",
        "Button",
        "Textile",
    ),
    "abstract": (
        "Love",
        "Fear",
        "Hope",
        "Joy",
        "Sadness",
        "Anger",
        "Peace",
        "War",
        "Life",
        "Death",
        "Health",
        "Disease",
        "Pain",
        "Dream",
        "Memory",
        "Thought",
        "Idea",
        "Truth",
        "Justice",
        "Freedom",
        "Power (political science)",
        "Money",
        "Trade",
        "Work (human activity)",
        "Play (activity)",
        "Music",
        "Song",
        "Dance",
        "Storytelling",
        "Language",
        "Word",
        "Name",
        "Number",
        "Color",
        "Shape",
        "Circle",
        "Square",
        "Line (geometry)",
        "Point (geometry)",
    ),
    "actions": (
        "Eating",
        "Drinking",
        "Sleep",
        "Walking",
        "Running",
        "Swimming",
        "Flight",
        "Sitting",
        "Standing",
        "Reading",
        "Writing",
        "Drawing",
        "Singing",
        "Learning",
        "Education",
        "Feeling",
        "Speech",
        "Hearing",
        "Visual perception",
        "Agriculture",
        "Hunting",
        "Cooking",
    ),
}

TITLE_FAMILY = {
    title: family
    for family, titles in CONCEPT_GROUPS.items()
    for title in titles
}

_CJK_RANGES = (
    (0x0900, 0x097F),  # Devanagari
    (0x3040, 0x30FF),  # Hiragana / Katakana
    (0x3400, 0x4DBF),  # CJK Extension A
    (0x4E00, 0x9FFF),  # CJK Unified
    (0xAC00, 0xD7AF),  # Hangul
)


def _is_cjk_char(ch: str) -> bool:
    code = ord(ch)
    return any(lo <= code <= hi for lo, hi in _CJK_RANGES)


def _cache_key(titles: tuple[str, ...], languages: tuple[str, ...]) -> str:
    raw = "bulk\n" + "\n".join(titles) + "\n--\n" + "|".join(languages)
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
        "props": "labels|aliases|descriptions|sitelinks",
        "sitefilter": "enwiki",
        "languages": "|".join(languages),
        "format": "json",
    }
    url = WIKIDATA_API + "?" + urlencode(params)
    name = _cache_key(titles, languages)
    return fetch_json(
        url,
        Path(cache_dir) / "entities" / f"{name}.json",
        offline=offline,
        timeout=180,
        retries=3,
        backoff=15.0,
    )


def _valid_alias(alias: str, label: str) -> bool:
    text = alias.strip()
    if not text or len(text) > 60:
        return False
    if text.casefold() == label.strip().casefold():
        return False
    folded = text.casefold()
    if any(bad in folded for bad in ("http://", "https://", "disambiguation", "category:")):
        return False
    if not any(ch.isalpha() for ch in text):
        return False
    # A single Latin/Cyrillic/Arabic letter is too ambiguous to keep; a single
    # Han/Kana/Hangul/Devanagari character can be a real surface form.
    if len(text) == 1 and not _is_cjk_char(text):
        return False
    return True


def _aliases(entity: dict[str, Any], lang: str) -> list[str]:
    rows = (entity.get("aliases") or {}).get(lang) or []
    out: list[str] = []
    seen: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            continue
        value = str(row.get("value") or "").strip()
        if not value:
            continue
        key = normalize_surface(value)
        if key in seen:
            continue
        seen.add(key)
        out.append(value)
    return out


def _add_entity(
    result: BuildResult,
    cid: str,
    entity: dict[str, Any],
    languages: tuple[str, ...],
    family: str,
) -> None:
    for lang in languages:
        label = _label(entity, lang)
        if label:
            result.witnesses.append(
                Witness(
                    concept_id=cid,
                    lang=lang,
                    surface=label,
                    source="wikidata",
                    confidence=1.0,
                    note="label",
                )
            )
        kept = 0
        for alias in _aliases(entity, lang):
            if kept >= MAX_ALIASES_PER_LANGUAGE:
                break
            if not _valid_alias(alias, label or ""):
                continue
            result.witnesses.append(
                Witness(
                    concept_id=cid,
                    lang=lang,
                    surface=alias,
                    source="wikidata",
                    confidence=ALIAS_CONFIDENCE,
                    note="alias",
                )
            )
            kept += 1


def load_wikidata_bulk(
    languages: tuple[str, ...],
    *,
    cache_dir: Path,
    offline: bool = False,
) -> BuildResult:
    result = BuildResult(
        meta={
            "wikidata_bulk": {
                "api": WIKIDATA_API,
                "license": "CC0 1.0",
                "method": "wbgetentities by enwiki title; exact sitelink/label match; labels + bounded aliases",
                "groups": {name: len(titles) for name, titles in CONCEPT_GROUPS.items()},
                "titles": list(TITLE_FAMILY),
                "max_aliases_per_language": MAX_ALIASES_PER_LANGUAGE,
                "alias_confidence": ALIAS_CONFIDENCE,
            }
        }
    )
    languages = tuple(dict.fromkeys(languages + ("en",)))
    titles = tuple(TITLE_FAMILY)
    batches = [titles[i : i + BATCH] for i in range(0, len(titles), BATCH)]

    found: dict[str, tuple[str, dict[str, Any]]] = {}
    for batch in batches:
        try:
            doc = _fetch_batch(batch, languages, cache_dir=cache_dir, offline=offline)
        except Exception as exc:  # noqa: BLE001
            result.meta["wikidata_bulk"]["blocked"] = f"{type(exc).__name__}: {exc}"
            result.warnings.append(f"wikidata bulk batch blocked: {type(exc).__name__}: {exc}")
            continue
        entities = {
            qid: ent
            for qid, ent in (doc.get("entities") or {}).items()
            if not str(qid).startswith("-") and isinstance(ent, dict)
        }
        for title in batch:
            hit = _entity_by_title(title, entities)
            if hit is None:
                result.unresolved.append(
                    {"source": "wikidata_bulk", "title": title, "reason": "not found"}
                )
                continue
            found[title] = hit

    per_language: dict[str, dict[str, int]] = {}
    seen_qids: set[str] = set()
    for title, (qid, entity) in found.items():
        family = TITLE_FAMILY[title]
        cid = concept_key("wd", qid)
        if qid not in seen_qids:
            seen_qids.add(qid)
            result.concepts.append(
                Concept(
                    id=cid,
                    family=family,
                    label=_label(entity, "en") or title,
                    external_ids={"wikidata": qid},
                )
            )
        before = len(result.witnesses)
        _add_entity(result, cid, entity, languages, family)
        added = result.witnesses[before:]
        row = per_language.setdefault(qid, {"witnesses": 0, "languages": 0, "aliases": 0})
        row["witnesses"] += len(added)
        row["aliases"] += sum(1 for w in added if w.note == "alias")
        row["languages"] += len({w.lang for w in added})

    result.meta["wikidata_bulk"].update(
        {
            "resolved": len(found),
            "requested": len(titles),
            "unique_entities": len(seen_qids),
            "aliases": sum(row["aliases"] for row in per_language.values()),
            "per_language": dict(
                sorted(
                    {
                        lang: {
                            "labels": sum(
                                1
                                for w in result.witnesses
                                if w.lang == lang and w.note == "label"
                            ),
                            "aliases": sum(
                                1
                                for w in result.witnesses
                                if w.lang == lang and w.note == "alias"
                            ),
                        }
                        for lang in languages
                    }.items()
                )
            ),
        }
    )
    return result
