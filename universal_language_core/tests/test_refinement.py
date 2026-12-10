"""Contracts for the expanded (0.4.0) concept fixture.

The refinement keeps the algebra unchanged and widens the evidence:

* 30 CLDR languages instead of 15;
* a curated Wikidata CC0 bulk concept set with labels and bounded aliases;
* homonyms stay in the table and are reported by the ambiguity diagnostic.

These tests assert the data contract, not the correctness of every upstream
label.
"""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from universal_language_core import LanguageCore

PROJECT = Path(__file__).resolve().parents[2]
FIXTURE = PROJECT / "fixtures" / "langcore" / "langcore-v1.json"


class RefinementTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.doc = json.loads(FIXTURE.read_text(encoding="utf-8"))
        cls.core = LanguageCore.from_dict(cls.doc)

    def test_expanded_language_surface(self) -> None:
        self.assertGreaterEqual(len(self.core.languages), 30)
        for lang in (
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
        ):
            self.assertIn(lang, self.core.languages)
        stats = self.core.stats()
        for family in ("months", "weekdays", "territories", "languages", "units"):
            self.assertEqual(
                stats["families"][family]["languages"],
                len(self.core.languages),
            )

    def test_expanded_concepts_and_bulk_provenance(self) -> None:
        self.assertGreaterEqual(len(self.core.concepts), 400)
        bulk = self.core.sources.get("wikidata_bulk") or {}
        self.assertEqual(bulk.get("license"), "CC0 1.0")
        self.assertGreaterEqual(bulk.get("resolved", 0), 300)
        self.assertEqual(bulk.get("resolved"), bulk.get("requested"))
        self.assertGreater(bulk.get("aliases", 0), 5000)
        self.assertIn("wikidata", self.core.table.sources())

    def test_alias_confidence_and_notes(self) -> None:
        rows = [w for w in self.core.table.witnesses() if w.source == "wikidata"]
        self.assertTrue(any(w.note == "alias" and w.confidence < 1 for w in rows))
        self.assertTrue(any(w.note == "label" and w.confidence == 1 for w in rows))

    def test_confidence_filter_excludes_aliases(self) -> None:
        labels = {
            (w.concept_id, w.lang, w.surface)
            for w in self.core.table.witnesses()
            if w.confidence >= 1.0
        }
        sample = next(
            w
            for w in self.core.table.witnesses()
            if w.note == "alias"
            and w.confidence < 1.0
            and (w.concept_id, w.lang, w.surface) not in labels
        )
        self.assertIn(
            sample.concept_id,
            self.core.resolve(sample.lang, sample.surface),
        )
        filtered = self.core.resolve(
            sample.lang, sample.surface, min_confidence=1.0
        )
        self.assertNotIn(sample.concept_id, filtered)

    def test_expanded_families_present(self) -> None:
        families = {c.family for c in self.core.concepts.values()}
        for family in (
            "body",
            "kinship",
            "animals",
            "nature",
            "food",
            "time",
            "places",
            "transport",
            "technology",
            "clothing",
            "abstract",
            "actions",
        ):
            self.assertIn(family, families)

    def test_cross_source_agreement_remains_zero_conflict(self) -> None:
        report = self.core.audit_agreement()
        self.assertGreater(report["concepts_with_multiple_sources"], 500)
        self.assertEqual(report["conflicts"], [])

    def test_quarantine_and_grammar_preserved(self) -> None:
        self.assertTrue(self.core.sources["quarantine"]["records"])
        self.assertEqual(
            {source["language"] for source in self.core.grammar["sources"]},
            {"en", "zh", "de"},
        )
        self.assertGreaterEqual(len(self.core.grammar["witnesses"]), 80000)

    def test_every_witness_round_trips(self) -> None:
        bad = [
            {
                "concept_id": w.concept_id,
                "lang": w.lang,
                "surface": w.surface,
            }
            for w in self.core.table.witnesses()
            if w.concept_id not in self.core.resolve(w.lang, w.surface)
        ]
        self.assertEqual(bad[:5], [])


if __name__ == "__main__":
    unittest.main()
