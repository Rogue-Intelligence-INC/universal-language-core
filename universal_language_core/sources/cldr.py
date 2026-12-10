"""Unicode CLDR source.

CLDR gives us language-independent *keys* (month 1, weekday 0, territory US,
language zh, unit length-meter) and resolved display names per locale.  That is
exactly the shape the core wants: canonical key -> surface form.

Remote data is cached under ``.cache/langcore/cldr``.  A failed locale is
recorded as a warning and skipped; nothing is invented.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..identity import Concept, concept_key
from ..witnesses import Witness
from . import BuildResult, fetch_json

CLDR_BASE = "https://raw.githubusercontent.com/unicode-org/cldr-json/main/cldr-json"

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

TERRITORY_CODES = (
    "US", "CN", "JP", "DE", "FR", "ES", "RU", "SA", "KR", "IN",
    "GB", "BR", "CA", "AU", "IT", "NL", "PL", "TR", "PT", "MX",
    "EG", "NG", "ZA", "AR", "ID", "TH", "VN", "UA", "SE", "CH",
)

LANGUAGE_CODES = (
    "en", "zh", "ja", "de", "fr", "es", "ru", "ar", "ko", "hi",
    "pt", "it", "nl", "pl", "tr", "sv", "da", "fi", "el", "he",
    "fa", "ur", "th", "vi", "id", "ms", "cs", "ro", "hu", "uk",
)

UNIT_KEYS = (
    "length-meter",
    "length-kilometer",
    "length-centimeter",
    "length-mile",
    "mass-kilogram",
    "mass-gram",
    "duration-second",
    "duration-minute",
    "duration-hour",
    "duration-day",
    "temperature-celsius",
    "temperature-fahrenheit",
    "volume-liter",
    "volume-milliliter",
    "speed-kilometer-per-hour",
    "area-square-meter",
    "digital-gigabyte",
    "digital-megabyte",
    "energy-joule",
    "power-watt",
)

MONTH_ORDINALS = tuple(range(1, 13))
WEEKDAYS = (("sun", 0), ("mon", 1), ("tue", 2), ("wed", 3), ("thu", 4), ("fri", 5), ("sat", 6))

_SKIP = {"", "↑↑↑", "null", "None"}


def _clean(value: Any) -> str | None:
    if isinstance(value, str):
        text = value.strip()
        return text if text not in _SKIP else None
    return None


def _display(value: Any) -> str | None:
    """Pull a display name out of a string or a CLDR unit object."""
    text = _clean(value)
    if text:
        return text
    if isinstance(value, dict):
        for key in ("displayName", "unitPattern-count-one", "unitPattern-count-other"):
            if key in value:
                got = _display(value[key])
                if got:
                    return got
    return None


def _concept_id(family: str, key: str) -> str:
    if family == "months":
        return concept_key("cldr", "month", key)
    if family == "weekdays":
        return concept_key("cldr", "weekday", key)
    if family == "territories":
        return concept_key("cldr", "territory", key)
    if family == "languages":
        return concept_key("cldr", "language", key)
    if family == "units":
        return concept_key("cldr", "unit", key)
    return concept_key("cldr", family, key)


def load_cldr(
    languages: tuple[str, ...] = DEFAULT_LANGUAGES,
    *,
    cache_dir: Path,
    offline: bool = False,
) -> BuildResult:
    result = BuildResult(
        meta={
            "cldr": {
                "base": CLDR_BASE,
                "license": "Unicode License v3",
                "families": ["months", "weekdays", "territories", "languages", "units"],
            }
        }
    )
    cache_dir = Path(cache_dir)

    collected: dict[tuple[str, str], dict[str, str]] = {}
    ordinals: dict[tuple[str, str], int] = {}

    def add(family: str, key: str, lang: str, surface: Any, ordinal: int | None = None) -> None:
        text = _clean(surface)
        if not text:
            return
        collected.setdefault((family, key), {})[lang] = text
        if ordinal is not None:
            ordinals[(family, key)] = ordinal

    for loc in languages:
        try:
            dates = fetch_json(
                f"{CLDR_BASE}/cldr-dates-full/main/{loc}/ca-gregorian.json",
                cache_dir / "dates" / f"{loc}.json",
                offline=offline,
            )
            cal = dates["main"][loc]["dates"]["calendars"]["gregorian"]
            for ordinal in MONTH_ORDINALS:
                add("months", str(ordinal), loc, cal["months"]["format"]["wide"].get(str(ordinal)), ordinal)
            for name, ordinal in WEEKDAYS:
                add("weekdays", str(ordinal), loc, cal["days"]["format"]["wide"].get(name), ordinal)
        except Exception as exc:  # noqa: BLE001 - recorded, not hidden
            result.warnings.append(f"cldr dates {loc}: {type(exc).__name__}: {exc}")

        try:
            names = fetch_json(
                f"{CLDR_BASE}/cldr-localenames-full/main/{loc}/territories.json",
                cache_dir / "territories" / f"{loc}.json",
                offline=offline,
            )
            territories = names["main"][loc]["localeDisplayNames"]["territories"]
            for code in TERRITORY_CODES:
                add("territories", code, loc, territories.get(code))
        except Exception as exc:  # noqa: BLE001
            result.warnings.append(f"cldr territories {loc}: {type(exc).__name__}: {exc}")

        try:
            names = fetch_json(
                f"{CLDR_BASE}/cldr-localenames-full/main/{loc}/languages.json",
                cache_dir / "languages" / f"{loc}.json",
                offline=offline,
            )
            language_names = names["main"][loc]["localeDisplayNames"]["languages"]
            for code in LANGUAGE_CODES:
                add("languages", code, loc, language_names.get(code))
        except Exception as exc:  # noqa: BLE001
            result.warnings.append(f"cldr languages {loc}: {type(exc).__name__}: {exc}")

        try:
            units = fetch_json(
                f"{CLDR_BASE}/cldr-units-full/main/{loc}/units.json",
                cache_dir / "units" / f"{loc}.json",
                offline=offline,
            )
            long_units = units["main"][loc]["units"]["long"]
            for unit in UNIT_KEYS:
                add("units", unit, loc, _display(long_units.get(unit)))
        except Exception as exc:  # noqa: BLE001
            result.warnings.append(f"cldr units {loc}: {type(exc).__name__}: {exc}")

    for (family, key), surfaces in sorted(collected.items()):
        cid = _concept_id(family, key)
        label = surfaces.get("en") or key
        ordinal = ordinals.get((family, key))
        result.concepts.append(
            Concept(
                id=cid,
                family=family,
                label=str(label),
                ordinal=ordinal,
                external_ids={"cldr": key},
            )
        )
        for lang, surface in sorted(surfaces.items()):
            result.witnesses.append(
                Witness(concept_id=cid, lang=lang, surface=surface, source="cldr")
            )

    return result
