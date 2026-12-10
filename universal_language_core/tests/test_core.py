"""Tests for the language core (no network access)."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

from universal_language_core import Concept, ConceptSet, LanguageCore, Witness, surface_units
from universal_language_core.adapters.boost import BoostLanguageAdapter
from universal_language_core.adapters.protocol import handle
from universal_language_core.identity import is_lossless

PROJECT = Path(__file__).resolve().parents[2]
FIXTURE = PROJECT / "fixtures" / "langcore" / "langcore-v1.json"


def load_core() -> LanguageCore:
    return LanguageCore.from_dict(json.loads(FIXTURE.read_text(encoding="utf-8")))


class TestIdentity(unittest.TestCase):
    def test_devanagari_marks_are_kept(self) -> None:
        for text in ("तीन", "दो", "पाँच", "लाल"):
            self.assertTrue(is_lossless(text), text)
            self.assertEqual("".join(surface_units(text)), text)
        self.assertEqual("".join(surface_units("तीन")), "तीन")
        self.assertNotEqual("".join(surface_units("तीन")), "तन")


class TestConceptSet(unittest.TestCase):
    def test_algebra(self) -> None:
        a = ConceptSet(["1", "2", "3"])
        b = ConceptSet(["3", "4"])
        self.assertEqual(set(a | b), {"1", "2", "3", "4"})
        self.assertEqual(set(a & b), {"3"})
        self.assertEqual(set(a - b), {"1", "2"})
        self.assertEqual(set(a ^ b), {"1", "2", "4"})
        self.assertEqual(len(a), 3)


class TestFixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not FIXTURE.is_file():
            raise unittest.SkipTest(f"missing fixture: {FIXTURE}")
        cls.core = load_core()
        cls.adapter = BoostLanguageAdapter(cls.core)

    def test_fixture_integrity(self) -> None:
        core = self.core
        self.assertGreater(len(core.concepts), 300)
        # The expanded table deliberately keeps cross-concept homonyms and
        # reports them instead of silently dropping a source.  The invariant is
        # that every reported ambiguity is real and the algebra abstains.
        for row in core.table.ambiguities():
            self.assertGreater(len(row["concept_ids"]), 1)
            self.assertEqual(
                set(core.resolve(row["lang"], row["surface"])),
                set(row["concept_ids"]),
            )
            self.assertIsNone(core.resolve_one(row["lang"], row["surface"]))
        self.assertEqual(set(core.table.sources()), {"cldr", "seed", "wikidata"})
        for witness in core.table.witnesses():
            self.assertIn(witness.concept_id, core.concepts)
            self.assertTrue(witness.surface.strip())

    def test_round_trip(self) -> None:
        core = self.core
        checked = 0
        for concept in list(core.concepts.values())[:40]:
            for lang in core.languages:
                surface = core.project_one(concept.id, lang)
                if surface is None:
                    continue
                self.assertIn(concept.id, core.resolve(lang, surface))
                checked += 1
        self.assertGreater(checked, 100)

    def test_cross_source_agreement(self) -> None:
        report = self.core.audit_agreement()
        self.assertEqual(report["conflicts"], [])
        self.assertGreater(report["concepts_with_multiple_sources"], 0)

    def test_successor(self) -> None:
        core = self.core
        self.assertEqual(core.successor("cldr:month:12"), "cldr:month:1")
        self.assertEqual(core.successor("cldr:weekday:6"), "cldr:weekday:0")
        self.assertIsNone(core.successor("seed:number:10"))
        self.assertEqual(core.predecessor("cldr:month:1"), "cldr:month:12")

    def test_delete_restore(self) -> None:
        core = load_core()
        cid = "seed:color:blue"
        self.assertIn(cid, core.concepts)
        snapshot = core.delete_concept(cid)
        self.assertNotIn(cid, core.concepts)
        for lang in core.languages:
            self.assertEqual(core.project(cid, lang), ())
        core.restore(snapshot or {})
        self.assertIn(cid, core.concepts)
        self.assertTrue(core.project_one(cid, "en"))

    def test_unknown_and_ambiguous_abstain(self) -> None:
        core = self.core
        self.assertIsNone(core.resolve_one("en", "zz-not-a-concept"))
        tiny = LanguageCore(languages=("en",))
        tiny.add_concept(Concept("a", "test", "colour"))
        tiny.add_concept(Concept("b", "test", "fruit"))
        tiny.add_witness(Witness("a", "en", "orange", "test"))
        tiny.add_witness(Witness("b", "en", "orange", "test"))
        self.assertIsNone(tiny.resolve_one("en", "orange"))
        self.assertEqual(set(tiny.resolve("en", "orange")), {"a", "b"})

    def test_verify_external(self) -> None:
        core = self.core
        cid = "seed:color:blue"
        surface = core.project_one(cid, "zh")
        self.assertIsNotNone(surface)
        report = core.verify_external(
            [
                {"concept_id": cid, "lang": "zh", "surface": surface},
                {"concept_id": cid, "lang": "zh", "surface": "zz-not-a-concept"},
            ]
        )
        self.assertEqual(report["accepted"], 1)
        self.assertEqual(report["rejected"], 1)

    def test_cjk_weak_match(self) -> None:
        res = self.core.scan("zh", "蓝色的天空里有三只鸟")
        self.assertIn("seed:color:blue", res.concept_ids)
        self.assertNotIn("cldr:unit:duration-day", res.concept_ids)
        self.assertTrue(res.weak)
        # Boundary regression: single Han char at start/end of a longer string.
        for text in ("天空", "三个", "天", "三"):
            self.core.scan("zh", text)

    def test_count_single_id_string(self) -> None:
        # A single id string is one element, not an iterable of characters.
        self.assertEqual(self.core.count("seed:color:blue"), 1)
        self.assertEqual(self.core.count(["a", "b", "b"]), 2)

    def test_adapter_cross_language(self) -> None:
        adapter = self.adapter
        positive = adapter.check_answer("en", "is the sky blue", "蓝色", answer_lang="zh")
        self.assertTrue(positive.ok)
        negative = adapter.check_answer("en", "is the sky blue", "red")
        self.assertFalse(negative.ok)
        self.assertTrue(negative.should_abstain)

    def test_protocol(self) -> None:
        core = self.core
        response = handle(core, {"op": "resolve", "lang": "zh", "surface": core.project_one("seed:color:blue", "zh")})
        self.assertTrue(response["ok"])
        self.assertIn("seed:color:blue", response["result"]["concept_ids"])
        response = handle(core, {"op": "successor", "concept_id": "cldr:month:12"})
        self.assertEqual(response["result"]["successor"], "cldr:month:1")
        response = handle(core, {"op": "set", "a": ["1", "2"], "b": ["2", "3"], "set_op": "intersection"})
        self.assertEqual(response["result"]["ids"], ["2"])
        response = handle(core, {"op": "nope"})
        self.assertFalse(response["ok"])


if __name__ == "__main__":
    unittest.main()
