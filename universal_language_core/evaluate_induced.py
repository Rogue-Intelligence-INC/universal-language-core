#!/usr/bin/env python3
"""Evaluate the induced fuzzy layer against held-out multilingual wordnets.

The shipped artifact is induced from OMW English, ConceptNet and Wiktextract.
The other OMW languages are *not* used to build it, so their lemma->synset
pairs are an independent check: given a surface, does the induced membership
vector put the wordnet synset near the top?

These wordnets have mixed licenses, so only aggregate numbers are written to
the report; no lemma rows are copied into the distributable artifact.

Usage::

    python -m universal_language_core.evaluate_induced \
        --artifact fixtures/induced/induced-v1.jsonl.gz \
        --omw D:\\...\\omw-2.0 \
        --report reports/langcore/induced-eval-v1.json
"""

from __future__ import annotations

import argparse
import json
import random
import statistics
import time
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .induced import InducedCore, normalize_key

PROJECT = Path(__file__).resolve().parents[1]
DEFAULT_REPORT = PROJECT / "reports" / "langcore" / "induced-eval-v1.json"

OMW_LANG = {
    "arb": "ar",
    "cmn": "zh",
    "zsm": "ms",
    "nb": "nb",
    "nn": "nb",
    "en": "en",
    "hr": "sh",
    "sr": "sh",
    "iwn": "it",
}


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def parse_wordnet(path: Path) -> tuple[str, dict[str, set[str]]]:
    """Return (language, surface -> set(ILI))."""
    language = ""
    entries: list[tuple[str, list[str]]] = []
    synset_ili: dict[str, str] = {}
    for event, element in ET.iterparse(str(path), events=("end",)):
        tag = element.tag
        if tag == "Lexicon":
            language = (element.get("language") or "").split("-")[0].lower()
        elif tag == "LexicalEntry":
            lemma = element.find("Lemma")
            if lemma is not None:
                surface = normalize_key(lemma.get("writtenForm") or "")
                senses = [s.get("synset") or "" for s in element.findall("Sense")]
                if surface and senses:
                    entries.append((surface, senses))
            element.clear()
        elif tag == "Synset":
            synset = element.get("id")
            ili = element.get("ili")
            if synset and ili:
                synset_ili[synset] = ili
            element.clear()
    out: dict[str, set[str]] = defaultdict(set)
    for surface, senses in entries:
        for sense in senses:
            ili = synset_ili.get(sense)
            if ili:
                out[surface].add(ili)
    return OMW_LANG.get(language, language), dict(out)


def evaluate_language(
    core: InducedCore, lang: str, rows: dict[str, set[str]]
) -> dict[str, Any]:
    covered = 0
    top1 = 0
    top5 = 0
    reciprocal = 0.0
    strict_total = 0
    strict_top1 = 0
    by_size: dict[int, Counter[str]] = defaultdict(Counter)
    started = time.time()
    for surface, ilis in rows.items():
        degrees = core.membership(lang, surface)
        strict = len(ilis) == 1
        if strict:
            strict_total += 1
        if not degrees:
            by_size[len(ilis)]["uncovered"] += 1
            continue
        covered += 1
        ranked_ili: list[str] = []
        for row in degrees:
            concept = core.concept(row.concept_id)
            if concept and concept["ili"]:
                ranked_ili.append(concept["ili"])
            if len(ranked_ili) >= 5:
                break
        hit1 = bool(ranked_ili) and ranked_ili[0] in ilis
        hit5 = any(ili in ilis for ili in ranked_ili[:5])
        if hit1:
            top1 += 1
            if strict:
                strict_top1 += 1
        if hit5:
            top5 += 1
        rank = next((i + 1 for i, ili in enumerate(ranked_ili) if ili in ilis), None)
        if rank:
            reciprocal += 1.0 / rank
        bucket = by_size[len(ilis)]
        bucket["total"] += 1
        if hit1:
            bucket["top1"] += 1
    total = len(rows)
    return {
        "language": lang,
        "lemmas": total,
        "covered": covered,
        "coverage": round(covered / total, 4) if total else None,
        "top1_covered": round(top1 / covered, 4) if covered else None,
        "top5_covered": round(top5 / covered, 4) if covered else None,
        "mrr_covered": round(reciprocal / covered, 4) if covered else None,
        "top1_overall": round(top1 / total, 4) if total else None,
        "single_sense_lemmas": strict_total,
        "single_sense_top1": (
            round(strict_top1 / strict_total, 4) if strict_total else None
        ),
        "polysemy_buckets": {
            str(size): dict(counter) for size, counter in sorted(by_size.items())
        },
        "seconds": round(time.time() - started, 1),
    }


def algebra_checks(core: InducedCore) -> dict[str, Any]:
    """Deterministic checks that the fuzzy operators behave as claimed."""
    rng = random.Random(0)
    ids = list(core.concepts)
    sample = rng.sample(ids, min(400, len(ids)))

    def random_relation() -> dict[str, dict[str, float]]:
        rel: dict[str, dict[str, float]] = {}
        for src in sample:
            row = {}
            for dst in rng.sample(sample, 3):
                row[dst] = round(rng.random(), 6)
            rel[src] = row
        return rel

    a, b, c = random_relation(), random_relation(), random_relation()
    left = core.compose(core.compose(a, b), c)
    right = core.compose(a, core.compose(b, c))
    # Float multiplication is not exactly associative at the last bit; compare
    # the semiring result with a tolerance instead of claiming bit equality.
    assoc = True
    for src in set(left) | set(right):
        lrow, rrow = left.get(src, {}), right.get(src, {})
        if set(lrow) != set(rrow):
            assoc = False
            break
        if any(abs(lrow[k] - rrow[k]) > 1e-9 for k in lrow):
            assoc = False
            break

    hypernym = core.relation_matrix("hypernym")
    sub_nodes = {node for src in sample for node in [src, *hypernym.get(src, {})]}
    sub = {
        node: {
            dst: w
            for dst, w in hypernym.get(node, {}).items()
            if dst in sub_nodes
        }
        for node in sub_nodes
    }
    closure = core.closure(sub, max_iter=32)
    monotone = all(
        weight <= 1.0 + 1e-9
        for row in closure.values()
        for weight in row.values()
    )
    identity = all(
        closure.get(node, {}).get(node, 0.0) >= 1.0 - 1e-9 for node in sub_nodes
    )

    # Max-product image is monotone in the input vector.
    vector = {node: round(rng.random(), 6) for node in sample[:50]}
    up = core.image(vector, hypernym)
    down = core.image({k: v * 0.5 for k, v in vector.items()}, hypernym)
    image_monotone = all(down.get(k, 0.0) <= up.get(k, 0.0) + 1e-9 for k in up)

    return {
        "composition_associative": assoc,
        "closure_in_unit_interval": monotone,
        "closure_reflexive": identity,
        "image_monotone": image_monotone,
        "sample_size": len(sample),
        "closure_sample_nodes": len(sub_nodes),
    }


def entropy_summary(core: InducedCore, sample: int = 100_000) -> dict[str, Any]:
    values: list[float] = []
    for (lang, surface) in list(core._membership)[:sample]:  # internal by design
        value = core.entropy(lang, surface)
        if value is not None:
            values.append(value)
    if not values:
        return {}
    values.sort()
    return {
        "sample": len(values),
        "mean": round(statistics.fmean(values), 4),
        "p50": round(values[len(values) // 2], 4),
        "p90": round(values[int(len(values) * 0.9)], 4),
        "max": round(values[-1], 4),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Evaluate the induced fuzzy layer")
    ap.add_argument("--artifact", type=Path, required=True)
    ap.add_argument("--omw", type=Path, required=True, help="directory of omw-* folders")
    ap.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    ap.add_argument("--languages", default="", help="comma-separated subset")
    ap.add_argument("--limit-per-language", type=int, default=0)
    args = ap.parse_args(argv)

    started = time.time()
    print(f"loading {args.artifact}", flush=True)
    core = InducedCore.from_path(args.artifact)
    print(f"loaded: {core.stats()['concepts']} concepts", flush=True)

    wanted = {x.strip() for x in args.languages.split(",") if x.strip()}
    results: list[dict[str, Any]] = []
    for folder in sorted(args.omw.iterdir()):
        if not folder.is_dir() or not folder.name.startswith("omw-"):
            continue
        code = folder.name[4:]
        lang = OMW_LANG.get(code, code)
        if lang == "en" or (wanted and lang not in wanted):
            continue
        xml = next(folder.glob("*.xml"), None)
        if xml is None:
            continue
        try:
            parsed_lang, rows = parse_wordnet(xml)
        except Exception as exc:  # a broken optional wordnet must not stop the run
            results.append({"language": lang, "error": f"{type(exc).__name__}: {exc}"})
            continue
        if args.limit_per_language and len(rows) > args.limit_per_language:
            rows = dict(list(rows.items())[: args.limit_per_language])
        row = evaluate_language(core, parsed_lang, rows)
        results.append(row)
        print(
            f"  {parsed_lang}: lemmas={row['lemmas']} coverage={row['coverage']} "
            f"top1={row['top1_covered']} top5={row['top5_covered']}",
            flush=True,
        )

    overall_lemmas = sum(r.get("lemmas", 0) for r in results)
    overall_covered = sum(r.get("covered", 0) for r in results)
    weighted_top1 = sum(
        (r.get("top1_covered") or 0) * r.get("covered", 0) for r in results
    )
    report = {
        "protocol": "induced-eval-v1",
        "generated_at": _now(),
        "artifact": str(args.artifact),
        "languages": results,
        "overall": {
            "lemmas": overall_lemmas,
            "covered": overall_covered,
            "coverage": round(overall_covered / overall_lemmas, 4)
            if overall_lemmas
            else None,
            "top1_covered": round(weighted_top1 / overall_covered, 4)
            if overall_covered
            else None,
        },
        "algebra": algebra_checks(core),
        "entropy": entropy_summary(core),
        "artifact_stats": core.stats(),
        "seconds": round(time.time() - started, 1),
        "note": (
            "Held-out OMW languages are evaluation-only; only aggregate metrics "
            "are recorded, because their licenses are mixed."
        ),
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(report["overall"], ensure_ascii=False))
    print(json.dumps(report["algebra"], ensure_ascii=False))
    print(f"wrote {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
