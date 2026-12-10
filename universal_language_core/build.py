#!/usr/bin/env python3
"""Build a ``langcore-v1`` fixture from the available multilingual sources.

Usage::

    python -m universal_language_core.build
    python -m universal_language_core.build --offline          # use the local cache only
    python -m universal_language_core.build --no-wikidata      # seed + CLDR only

The builder never writes into the Valhalla core.  Output goes to
``fixtures/langcore/langcore-v1.json`` and ``reports/langcore/build-v1.json``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .core import LanguageCore
from .identity import Concept
from .sources import BuildResult
from .sources.cldr import DEFAULT_LANGUAGES as CLDR_LANGUAGES
from .sources.cldr import load_cldr
from .sources.seed import DEFAULT_SEED, SEED_LANGUAGES, load_seed
from .sources.wikidata import load_wikidata
from .sources.wikidata_bulk import load_wikidata_bulk

PROJECT = Path(__file__).resolve().parents[1]
DEFAULT_OUT = PROJECT / "fixtures" / "langcore" / "langcore-v1.json"
DEFAULT_CACHE = PROJECT / ".cache" / "langcore"
DEFAULT_REPORT = PROJECT / "reports" / "langcore" / "build-v1.json"
VENDORED_SEED = PROJECT / "fixtures" / "langcore" / "seed_common_words.json"

CYCLIC_FAMILIES = {"months", "weekdays"}
ORDERED_FAMILIES = {"numbers", "months", "weekdays"}
FAMILY_ORDER = (
    "numbers",
    "colors",
    "months",
    "weekdays",
    "territories",
    "languages",
    "units",
    "basic",
)


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _atomic_write_json(path: Path, doc: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(doc, handle, indent=2, ensure_ascii=False)
            handle.write("\n")
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def merge(
    results: list[BuildResult],
    languages: tuple[str, ...],
    base: LanguageCore | None = None,
) -> LanguageCore:
    core = base if base is not None else LanguageCore(languages=languages)
    warnings: list[str] = list(core.notes)
    previous_build = core.sources.get("build") or {}
    unresolved: list[dict[str, Any]] = list(previous_build.get("unresolved") or [])
    sources: dict[str, Any] = core.sources

    for result in results:
        for concept in result.concepts:
            existing = core.concepts.get(concept.id)
            if existing is None:
                core.add_concept(concept)
                continue
            core.concepts[concept.id] = Concept(
                id=existing.id,
                family=existing.family or concept.family,
                label=existing.label or concept.label,
                ordinal=(
                    existing.ordinal
                    if existing.ordinal is not None
                    else concept.ordinal
                ),
                external_ids={**existing.external_ids, **concept.external_ids},
            )
        for witness in result.witnesses:
            if witness.concept_id not in core.concepts:
                warnings.append(
                    f"witness for unknown concept skipped: {witness.concept_id}"
                )
                continue
            core.table.add(witness)
        for key, value in result.meta.items():
            if key in sources and isinstance(sources[key], dict) and isinstance(value, dict):
                sources[key].update(value)
            else:
                sources[key] = value
        warnings.extend(result.warnings)
        unresolved.extend(result.unresolved)

    core.languages = tuple(
        dict.fromkeys((*core.languages, *languages, *core.table.languages()))
    )

    # Families: explicit order only where the source defines one.
    present = sorted({c.family for c in core.concepts.values()})
    ordered_families = [f for f in FAMILY_ORDER if f in present]
    ordered_families += [f for f in present if f not in FAMILY_ORDER]
    for family in ordered_families:
        members = [c for c in core.concepts.values() if c.family == family]
        if family in ORDERED_FAMILIES:
            members = [c for c in members if c.ordinal is not None]
            members.sort(key=lambda c: int(c.ordinal))
            core.set_family(
                family,
                [c.id for c in members],
                cyclic=family in CYCLIC_FAMILIES,
            )
        else:
            existing_spec = core.families.get(family)
            core.set_family(
                family,
                existing_spec.order if existing_spec else (),
                cyclic=False,
            )

    core.sources = sources
    core.notes = sorted(set(warnings))
    core.built_at = _now()
    core.sources.setdefault("build", {})
    core.sources["build"].update(
        {
            "generated_at": core.built_at,
            "unresolved": unresolved,
            "warnings": core.notes,
        }
    )
    return core


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Build the Valhalla language core fixture")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    ap.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    ap.add_argument("--seed-path", type=Path, default=None)
    ap.add_argument(
        "--languages",
        default=",".join(CLDR_LANGUAGES),
        help="comma-separated ISO codes (default: the CLDR languages)",
    )
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--no-seed", action="store_true")
    ap.add_argument("--no-cldr", action="store_true")
    ap.add_argument("--no-wikidata", action="store_true")
    ap.add_argument("--no-wikidata-bulk", action="store_true")
    ap.add_argument('--base-fixture',type=Path,help='extend a frozen concept fixture without refetching its sources')
    ap.add_argument('--extend',action='store_true',help='with --base-fixture, merge the enabled sources into the base')
    ap.add_argument('--grammar-manifest',type=Path,help='hashed UD materials; only included training files are consumed')
    ap.add_argument('--quarantine',type=Path,help='source-reviewed witnesses to exclude from the active table')
    ap.add_argument('--package-data',action='store_true',help='also install the same fixture as an explicit package resource')
    args = ap.parse_args(argv)

    languages = tuple(
        dict.fromkeys(x.strip() for x in args.languages.split(",") if x.strip())
    )
    if not languages:
        ap.error("--languages must not be empty")

    results: list[BuildResult] = []
    extend = not args.base_fixture or args.extend

    if extend and not args.no_seed:
        seed_path = args.seed_path
        if seed_path is None:
            seed_path = DEFAULT_SEED if DEFAULT_SEED.is_file() else VENDORED_SEED
        seed_langs = tuple(x for x in languages if x in SEED_LANGUAGES)
        if seed_langs:
            results.append(load_seed(seed_path, languages=seed_langs))
        else:
            results.append(
                BuildResult(warnings=[f"no seed languages overlap {languages}"])
            )

    if extend and not args.no_cldr:
        results.append(
            load_cldr(languages, cache_dir=args.cache / "cldr", offline=args.offline)
        )

    if extend and not args.no_wikidata:
        results.append(
            load_wikidata(languages, cache_dir=args.cache / "wikidata", offline=args.offline)
        )

    if extend and not args.no_wikidata_bulk:
        results.append(
            load_wikidata_bulk(
                languages, cache_dir=args.cache / "wikidata-bulk", offline=args.offline
            )
        )

    base = (
        LanguageCore.from_dict(json.loads(args.base_fixture.read_text(encoding='utf-8-sig')))
        if args.base_fixture
        else None
    )
    core = merge(results, languages, base=base)
    if args.quarantine:
        reviewed=json.loads(args.quarantine.read_text(encoding='utf-8-sig'))
        for row in reviewed:
            core.table.remove_witness(row['concept_id'],row['lang'],row['surface'])
        core.sources['quarantine']={'records':reviewed,'authority':'reviewed_source_disagreement_not_runtime_word_rules'}
    if args.grammar_manifest:
        from .sources.ud import extract_grammar
        core.grammar=extract_grammar(json.loads(args.grammar_manifest.read_text(encoding='utf-8-sig')))
    if not core.concepts:
        print("ERROR: no concepts were built", file=sys.stderr)
        return 2

    doc = core.to_dict()
    _atomic_write_json(args.out, doc)
    if args.package_data:_atomic_write_json(PROJECT/'universal_language_core'/'data'/'langcore-v1.json',doc)
    stats = core.stats()
    report = {
        "protocol": "langcore-build-v1",
        "generated_at": core.built_at,
        "out": str(args.out),
        "cache": str(args.cache),
        "offline": bool(args.offline),
        "languages": list(core.languages),
        "requested_languages": list(languages),
        "extended_from": str(args.base_fixture) if args.base_fixture else None,
        "sources": core.sources,
        "stats": stats,
        "warnings": core.notes,
        "unresolved": core.sources.get("build", {}).get("unresolved", []),
        'grammar':{'id':core.grammar.get('id'),'statistics':core.grammar.get('statistics',{}),
                   'profiles':len(core.grammar.get('profiles',{})),'witnesses':len(core.grammar.get('witnesses',[]))},
    }
    _atomic_write_json(args.report, report)

    print(f"wrote {args.out}")
    print(f"wrote {args.report}")
    print(
        "concepts={concepts} witnesses={witnesses} languages={languages}".format(
            concepts=stats["concepts"],
            witnesses=stats["witnesses"],
            languages=len(stats["languages"]),
        )
    )
    for family, row in stats["families"].items():
        print(
            f"  {family:12s} concepts={row['concepts']:3d} "
            f"witnesses={row['witnesses']:4d} languages={row['languages']:2d}"
        )
    if core.notes:
        print(f"warnings: {len(core.notes)}")
        for line in core.notes[:10]:
            print(f"  - {line}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
