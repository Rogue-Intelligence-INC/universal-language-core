#!/usr/bin/env python3
"""Self-test for the language core.

Runs the language-invariance claims on the built fixture and writes a machine
readable report.  No network access is required.

Run::

    python -m universal_language_core.selftest
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from itertools import combinations
from pathlib import Path
from typing import Any

from .adapters.boost import BoostLanguageAdapter
from .algebra import ConceptSet
from .core import LanguageCore
from .identity import Concept, is_lossless
from .witnesses import Witness

PROJECT = Path(__file__).resolve().parents[1]
DEFAULT_FIXTURE = PROJECT / "fixtures" / "langcore" / "langcore-v1.json"
DEFAULT_OUT = PROJECT / "reports" / "langcore" / "selftest-v1.json"


def _check(name: str, passed: int, total: int, **details: Any) -> dict[str, Any]:
    return {
        "name": name,
        "passed": passed,
        "total": total,
        "ratio": round(passed / total, 4) if total else None,
        "ok": total > 0 and passed == total,
        "details": details,
    }


def check_round_trip(core: LanguageCore) -> dict[str, Any]:
    ok = total = 0
    failures: list[dict[str, str]] = []
    for concept in core.concepts.values():
        for lang in core.languages:
            surface = core.project_one(concept.id, lang)
            if surface is None:
                continue
            total += 1
            hits = core.resolve(lang, surface)
            if concept.id in hits:
                ok += 1
            elif len(failures) < 20:
                failures.append(
                    {"concept_id": concept.id, "lang": lang, "surface": surface, "resolves_to": list(hits)}
                )
    return _check("surface_round_trip", ok, total, failures=failures)


def check_cross_language(core: LanguageCore) -> dict[str, Any]:
    ok = unique = total = 0
    failures: list[dict[str, Any]] = []
    families = sorted({c.family for c in core.concepts.values()})
    for family in families:
        ids = core.members(family)
        for lang_a, lang_b in combinations(core.languages, 2):
            common = {
                cid
                for cid in ids
                if core.project_one(cid, lang_a) and core.project_one(cid, lang_b)
            }
            for cid in common:
                total += 1
                surface_a = core.project_one(cid, lang_a) or ""
                surface_b = core.project_one(cid, lang_b) or ""
                hits_a = set(core.resolve(lang_a, surface_a))
                hits_b = set(core.resolve(lang_b, surface_b))
                # Invariance is containment: the projected surface must address
                # the same concept in both languages.  Homonyms are allowed but
                # must be reported by the ambiguity diagnostic, never dropped.
                if cid in hits_a and cid in hits_b:
                    ok += 1
                    if core.resolve_one(lang_a, surface_a) == cid and (
                        core.resolve_one(lang_b, surface_b) == cid
                    ):
                        unique += 1
                elif len(failures) < 20:
                    failures.append(
                        {
                            "concept_id": cid,
                            "lang_a": lang_a,
                            "surface_a": surface_a,
                            "hits_a": sorted(hits_a),
                            "lang_b": lang_b,
                            "surface_b": surface_b,
                            "hits_b": sorted(hits_b),
                        }
                    )
    result = _check(
        "cross_language_projection",
        ok,
        total,
        unique_ratio=round(unique / total, 4) if total else None,
        failures=failures,
    )
    return result


def check_set_algebra(core: LanguageCore) -> dict[str, Any]:
    ok = total = 0
    failures: list[dict[str, Any]] = []
    for family in ("numbers", "colors", "months", "weekdays", "territories", "units"):
        ids = sorted(core.members(family))
        if len(ids) < 2:
            continue
        cut = max(1, len(ids) // 2)
        a = ConceptSet(ids[:cut])
        b = ConceptSet(ids[cut:])
        for name, expected in (
            ("union", a | b),
            ("intersection", a & b),
            ("difference", a - b),
        ):
            for lang in core.languages:
                rendered = [core.project_one(cid, lang) for cid in expected]
                if any(x is None for x in rendered):
                    continue
                total += 1
                got: set[str] = set()
                for surface in rendered:
                    got |= set(core.resolve(lang, surface or ""))
                extras = got - set(expected)
                reported = all(
                    any(
                        extra in core.resolve(lang, surface or "")
                        and len(core.resolve(lang, surface or "")) > 1
                        for surface in rendered
                    )
                    for extra in extras
                )
                if set(expected) <= got and reported:
                    ok += 1
                elif len(failures) < 10:
                    failures.append(
                        {
                            "family": family,
                            "op": name,
                            "lang": lang,
                            "expected": sorted(expected),
                            "got": sorted(got),
                            "extras_reported": reported,
                        }
                    )
    return _check("set_algebra_invariance", ok, total, failures=failures)


def check_successor(core: LanguageCore) -> dict[str, Any]:
    ok = unique = total = 0
    homonyms: list[dict[str, Any]] = []
    for family in ("numbers", "months", "weekdays"):
        for cid in core.members(family):
            nxt = core.successor(cid)
            if nxt is None:
                continue
            for lang in core.languages:
                s1 = core.project_one(cid, lang)
                s2 = core.project_one(nxt, lang)
                if s1 is None or s2 is None:
                    continue
                total += 1
                hits = core.resolve(lang, s2)
                if nxt in hits:
                    ok += 1
                    if core.resolve_one(lang, s2) == nxt:
                        unique += 1
                    elif len(homonyms) < 10:
                        homonyms.append(
                            {
                                "lang": lang,
                                "surface": s2,
                                "concept_id": nxt,
                                "also": sorted(set(hits) - {nxt}),
                            }
                        )
    wraps = {
        "month_12_to_1": core.successor("cldr:month:12") == "cldr:month:1",
        "weekday_6_to_0": core.successor("cldr:weekday:6") == "cldr:weekday:0",
        "number_10_is_terminal": core.successor("seed:number:10") is None,
    }
    result = _check(
        "successor_invariance",
        ok,
        total,
        unique_ratio=round(unique / total, 4) if total else None,
        homonyms=homonyms,
    )
    result["details"]["cyclic_wrap"] = wraps
    result["ok"] = result["ok"] and all(wraps.values())
    return result


def check_delete(core: LanguageCore) -> dict[str, Any]:
    cid = "seed:color:blue"
    if cid not in core.concepts:
        cid = next(iter(core.concepts))
    langs = [lang for lang in core.languages if core.project_one(cid, lang)]
    snapshot = core.delete_concept(cid)
    gone = cid not in core.concepts and all(not core.project(cid, lang) for lang in langs)
    core.restore(snapshot or {})
    back = cid in core.concepts and all(core.project_one(cid, lang) for lang in langs)
    return _check("delete_all_languages", int(gone) + int(back), 2, languages=langs)


def check_abstain_unknown(core: LanguageCore) -> dict[str, Any]:
    probes = [f"zz-unknown-{i}" for i in range(20)]
    ok = 0
    for surface in probes:
        if core.resolve_one("en", surface) is None and not core.resolve("en", surface):
            ok += 1
    return _check("abstain_unknown_surface", ok, len(probes))


def check_abstain_ambiguous() -> dict[str, Any]:
    core = LanguageCore(languages=("en",))
    core.add_concept(Concept(id="a", family="test", label="orange-colour"))
    core.add_concept(Concept(id="b", family="test", label="orange-fruit"))
    core.add_witness(Witness("a", "en", "orange", "test"))
    core.add_witness(Witness("b", "en", "orange", "test"))
    hits = core.resolve("en", "orange")
    one = core.resolve_one("en", "orange")
    return _check(
        "abstain_ambiguous_surface",
        int(len(hits) == 2) + int(one is None),
        2,
        hits=list(hits),
    )


def check_consistency_gate(core: LanguageCore) -> dict[str, Any]:
    adapter = BoostLanguageAdapter(core)
    positive = adapter.check_answer("en", "is the sky blue", "蓝色", answer_lang="zh")
    negative = adapter.check_answer("en", "is the sky blue", "red")
    ungrounded = adapter.check_answer("en", "is the sky blue", "banana")
    ok = (
        int(positive.ok and not positive.should_abstain)
        + int(not negative.ok and negative.should_abstain)
        + int(not ungrounded.ok and ungrounded.should_abstain)
    )
    return _check(
        "cross_language_consistency_gate",
        ok,
        3,
        positive=positive.to_dict(),
        negative=negative.to_dict(),
        ungrounded=ungrounded.to_dict(),
    )


def check_surface_lossless(core: LanguageCore) -> dict[str, Any]:
    ok = total = 0
    bad: list[dict[str, str]] = []
    for witness in core.table.witnesses():
        total += 1
        if is_lossless(witness.surface):
            ok += 1
        elif len(bad) < 20:
            bad.append({"lang": witness.lang, "surface": witness.surface})
    return _check("surface_lossless", ok, total, lossy=bad)


def check_cross_source(core: LanguageCore) -> dict[str, Any]:
    report = core.audit_agreement()
    conflicts = report["conflicts"]
    return _check(
        "cross_source_agreement",
        int(not conflicts),
        1,
        concepts_with_multiple_sources=report["concepts_with_multiple_sources"],
        same_surface=report["same_surface"],
        synonym_or_variant=report["synonym_or_variant"],
        conflicts=conflicts[:10],
    )


def check_wrong_witness() -> dict[str, Any]:
    """Pure algebra cannot detect a self-consistent wrong witness; a verifier can."""
    core = LanguageCore(languages=("en",))
    core.add_concept(Concept(id="red", family="colors", label="red"))
    core.add_concept(Concept(id="blue", family="colors", label="blue"))
    # Correct table first.
    core.add_witness(Witness("red", "en", "red", "a"))
    core.add_witness(Witness("blue", "en", "blue", "a"))
    correct_verified = core.verify_external(
        [{"concept_id": "red", "lang": "en", "surface": "red"}]
    )["accepted"] == 1

    # Swap the surfaces.  The table is still internally consistent.
    swapped = LanguageCore(languages=("en",))
    swapped.add_concept(Concept(id="red", family="colors", label="red"))
    swapped.add_concept(Concept(id="blue", family="colors", label="blue"))
    swapped.add_witness(Witness("red", "en", "blue", "a"))
    swapped.add_witness(Witness("blue", "en", "red", "a"))
    pure_detects = bool(swapped.table.ambiguities())
    verifier = swapped.verify_external(
        [{"concept_id": "red", "lang": "en", "surface": "red"}]
    )
    return _check(
        "wrong_witness_needs_verifier",
        int(correct_verified) + int(not pure_detects) + int(verifier["rejected"] == 1),
        3,
        pure_algebra_detects_swap=pure_detects,
        verifier_rejects=verifier,
    )


def check_scan_cjk(core: LanguageCore) -> dict[str, Any]:
    res = core.scan("zh", "蓝色的天空里有三只鸟")
    strong = set(res.concept_ids)
    weak = set(res.weak_concept_ids)
    # Boundary regression: a single Han character at the start/end of a longer
    # string must not crash the scanner (empty neighbour guard).
    boundary = []
    for text in ("天空", "三个", "天", "三"):
        try:
            r = core.scan("zh", text)
            boundary.append({"text": text, "strong": list(r.concept_ids), "weak": list(r.weak_concept_ids)})
        except Exception as exc:  # noqa: BLE001
            boundary.append({"text": text, "error": f"{type(exc).__name__}: {exc}"})
    ok = (
        int("seed:color:blue" in strong)
        + int("cldr:unit:duration-day" not in strong)
        + int("cldr:unit:duration-day" in weak or "seed:number:3" in weak)
        + int(all("error" not in row for row in boundary))
    )
    return _check(
        "cjk_single_han_weak_match",
        ok,
        4,
        strong=sorted(strong),
        weak=sorted(weak),
        boundary=boundary,
        mentions=[m.to_dict() for m in res.mentions],
    )


def run(fixture: Path) -> dict[str, Any]:
    core = LanguageCore.from_dict(json.loads(fixture.read_text(encoding="utf-8")))
    checks = [
        check_round_trip(core),
        check_cross_language(core),
        check_set_algebra(core),
        check_successor(core),
        check_delete(core),
        check_abstain_unknown(core),
        check_abstain_ambiguous(),
        check_consistency_gate(core),
        check_surface_lossless(core),
        check_cross_source(core),
        check_wrong_witness(),
        check_scan_cjk(core),
    ]
    passed = sum(1 for c in checks if c["ok"])
    return {
        "protocol": "langcore-selftest-v1",
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "fixture": str(fixture),
        "core": {
            "concepts": len(core.concepts),
            "witnesses": len(core.table),
            "languages": list(core.languages),
            "sources": list(core.table.sources()),
        },
        "checks": checks,
        "summary": {
            "checks": len(checks),
            "passed": passed,
            "failed": len(checks) - passed,
            "ok": passed == len(checks),
        },
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Language core self-test")
    ap.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args(argv)

    report = run(args.fixture)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")
    for check in report["checks"]:
        mark = "OK " if check["ok"] else "FAIL"
        print(
            f"  [{mark}] {check['name']:34s} "
            f"{check['passed']}/{check['total']}"
        )
    print(
        "summary: {passed}/{checks} checks ok={ok}".format(**report["summary"])
    )
    return 0 if report["summary"]["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
