"""Seed vocabulary already present in the Valhalla manifests.

Only the two *positional* families are used as concepts: numbers 1..10 and the
ten colours.  The other lists (greetings, verbs, nouns) are not parallel
translations and are deliberately left alone.
"""

from __future__ import annotations

import json
from pathlib import Path

from ..identity import Concept, concept_key
from ..witnesses import Witness
from . import BuildResult

DEFAULT_SEED = Path(__file__).resolve().parents[2] / "fixtures" / "langcore" / "seed_common_words.json"
LEGACY_SEED = Path(
    r"C:\Users\jouly\Ai\Valhalla\manifestsys\hub\data\languages\vocabulary\common_words.json"
)
SEED_LANGUAGES = ("en", "zh", "ja", "de", "fr", "es", "ru", "ar", "ko", "hi")
COLOR_ORDER = (
    "red",
    "blue",
    "green",
    "yellow",
    "black",
    "white",
    "orange",
    "purple",
    "pink",
    "brown",
)


def _default_seed() -> Path:
    # Prefer the vendored fixture so the package is self-contained; fall back to
    # the original Valhalla path only if the fixture is absent.
    return DEFAULT_SEED if DEFAULT_SEED.is_file() else LEGACY_SEED


def load_seed(
    path: Path | None = None,
    *,
    languages: tuple[str, ...] = SEED_LANGUAGES,
) -> BuildResult:
    path = Path(path or _default_seed())
    result = BuildResult(
        meta={
            "seed": {
                "path": str(path),
                "kind": "local positional vocabulary",
                "families": ["numbers", "colors"],
            }
        }
    )
    if not path.is_file():
        result.warnings.append(f"seed file missing: {path}")
        return result

    doc = json.loads(path.read_text(encoding="utf-8"))
    en = doc.get("en") or {}

    numbers = en.get("numbers") or []
    for ordinal, label in enumerate(numbers, start=1):
        cid = concept_key("seed", "number", ordinal)
        result.concepts.append(
            Concept(id=cid, family="numbers", label=str(label), ordinal=ordinal)
        )
        for lang in languages:
            forms = (doc.get(lang) or {}).get("numbers") or []
            if ordinal <= len(forms) and forms[ordinal - 1]:
                result.witnesses.append(
                    Witness(
                        concept_id=cid,
                        lang=lang,
                        surface=str(forms[ordinal - 1]),
                        source="seed",
                    )
                )

    colors = en.get("colors") or []
    for index, label in enumerate(colors):
        cid = concept_key("seed", "color", str(label))
        result.concepts.append(Concept(id=cid, family="colors", label=str(label)))
        for lang in languages:
            forms = (doc.get(lang) or {}).get("colors") or []
            if index < len(forms) and forms[index]:
                result.witnesses.append(
                    Witness(
                        concept_id=cid,
                        lang=lang,
                        surface=str(forms[index]),
                        source="seed",
                    )
                )

    # Explicitly record non-parallel families so they are not mistaken for data.
    result.meta["seed"]["non_parallel"] = ["greetings", "common_verbs", "common_nouns"]
    return result
