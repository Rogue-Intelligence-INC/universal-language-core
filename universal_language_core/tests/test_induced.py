"""Contracts for the induced fuzzy layer (0.5.0).

Two layers are covered:

* a small synthetic graph exercises the algebra exactly, without depending on
  build inputs (composition, closure, image, path degree, abstention);
* the shipped artifact is checked when present, so the data contract (ILI ids,
  normalised degrees, language coverage, cross-lingual agreement) cannot drift
  silently.

The induced layer is additive: it does not rewrite the crisp ``langcore-v1``
fixture or its algebra.
"""

from __future__ import annotations

import json
import math
import tempfile
import unittest
from pathlib import Path

from universal_language_core import Degree, InducedCore


def _lines() -> list[str]:
    rows = [
        {"t": "c", "id": "c-dog", "i": "i1", "p": "n", "x": "noun.animal", "g": "dog", "l": ["dog"]},
        {"t": "c", "id": "c-animal", "i": "i2", "p": "n", "x": "noun.animal", "g": "animal", "l": ["animal"]},
        {"t": "c", "id": "c-mammal", "i": "i3", "p": "n", "x": "noun.animal", "g": "mammal", "l": ["mammal"]},
        {"t": "c", "id": "c-water", "i": "i4", "p": "n", "x": "noun.substance", "g": "water", "l": ["water"]},
        {"t": "c", "id": "c-liquid", "i": "i5", "p": "n", "x": "noun.substance", "g": "liquid", "l": ["liquid"]},
        {"t": "r", "s": "c-dog", "p": "hypernym", "o": "c-animal", "w": 1.0},
        {"t": "r", "s": "c-animal", "p": "hypernym", "o": "c-mammal", "w": 0.8},
        {"t": "r", "s": "c-water", "p": "hypernym", "o": "c-liquid", "w": 0.5},
        {"t": "m", "l": "ja", "x": "犬", "m": [["c-dog", 1.0, 4.0], ["c-animal", 0.25, 1.0]]},
        {"t": "m", "l": "es", "x": "perro", "m": [["c-dog", 1.0, 3.0]]},
        {"t": "m", "l": "en", "x": "dog", "m": [["c-dog", 1.0, 10.0]]},
        {"t": "m", "l": "zh", "x": "水", "m": [["c-water", 1.0, 2.0]]},
    ]
    return [json.dumps(row, ensure_ascii=False) for row in rows]


class SyntheticInducedTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.core = InducedCore.from_lines(_lines())

    def test_loading_and_normalisation(self) -> None:
        self.assertEqual(len(self.core), 5)
        self.assertEqual(self.core.concept("c-dog")["ili"], "i1")
        # Underscores, case and padding normalise to the same surface key.
        for variant in ("Perro", " PERRO ", "perro"):
            self.assertEqual(
                [row.concept_id for row in self.core.membership("es", variant)],
                ["c-dog"],
            )

    def test_membership_is_ranked_and_abstains(self) -> None:
        rows = self.core.membership("ja", "犬")
        self.assertEqual([row.concept_id for row in rows], ["c-dog", "c-animal"])
        self.assertEqual(rows[0], Degree("c-dog", 1.0, 4.0))
        self.assertEqual(self.core.best("ja", "犬").concept_id, "c-dog")
        self.assertEqual(self.core.membership("xx", "unknown"), [])
        self.assertIsNone(self.core.best("xx", "unknown"))

    def test_surfaces_reverse_index(self) -> None:
        hits = self.core.surfaces("c-dog")
        self.assertEqual([hit.lang for hit in hits], ["en", "ja", "es"])
        self.assertEqual([hit.lang for hit in self.core.surfaces("c-dog", lang="ja")], ["ja"])
        self.assertEqual(self.core.surfaces("missing"), [])

    def test_relations_and_path_degree(self) -> None:
        self.assertEqual(
            self.core.relations("c-dog"), [("hypernym", "c-animal", 1.0)]
        )
        matrix = self.core.relation_matrix("hypernym")
        self.assertEqual(matrix["c-dog"], {"c-animal": 1.0})
        self.assertAlmostEqual(self.core.path_degree("c-dog", "c-mammal"), 0.8)
        self.assertAlmostEqual(self.core.path_degree("c-dog", "c-animal"), 1.0)
        self.assertAlmostEqual(self.core.path_degree("c-water", "c-liquid"), 0.5)
        self.assertEqual(self.core.path_degree("c-dog", "c-liquid"), 0.0)

    def test_composition_is_associative(self) -> None:
        a = {"x": {"y": 0.9, "z": 0.4}}
        b = {"y": {"w": 0.7}, "z": {"w": 0.3, "v": 0.6}}
        c = {"w": {"u": 0.5}, "v": {"u": 0.8}}
        left = self.core.compose(self.core.compose(a, b), c)
        right = self.core.compose(a, self.core.compose(b, c))
        self.assertEqual(set(left), set(right))
        for src in left:
            self.assertEqual(set(left[src]), set(right[src]))
            for dst in left[src]:
                self.assertAlmostEqual(left[src][dst], right[src][dst], places=9)

    def test_max_min_composition(self) -> None:
        a = {"x": {"y": 0.9}}
        b = {"y": {"z": 0.6}}
        product = self.core.compose(a, b)
        minimum = self.core.compose(a, b, tnorm=min)
        self.assertAlmostEqual(product["x"]["z"], 0.54)
        self.assertAlmostEqual(minimum["x"]["z"], 0.6)

    def test_closure_is_reflexive_and_monotone(self) -> None:
        rel = {
            "a": {"b": 0.9},
            "b": {"c": 0.8},
        }
        closure = self.core.closure(rel)
        for node in ("a", "b", "c"):
            self.assertEqual(closure[node][node], 1.0)
        self.assertAlmostEqual(closure["a"]["c"], 0.72)
        for src, row in rel.items():
            for dst, weight in row.items():
                self.assertGreaterEqual(closure[src][dst], weight - 1e-12)
        self.assertAlmostEqual(closure["a"]["c"], 0.72, places=12)

    def test_closure_without_reflexivity(self) -> None:
        closure = self.core.closure({"a": {"b": 0.5}}, reflexive=False)
        self.assertNotIn("a", closure.get("a", {}))

    def test_image_is_monotone(self) -> None:
        rel = {"a": {"b": 0.5, "c": 0.25}}
        high = self.core.image({"a": 1.0}, rel)
        low = self.core.image({"a": 0.4}, rel)
        self.assertAlmostEqual(high["b"], 0.5)
        self.assertAlmostEqual(low["b"], 0.2)
        self.assertLessEqual(low["c"], high["c"])

    def test_set_operations(self) -> None:
        a = {"x": {"y": 0.4, "z": 0.9}}
        b = {"x": {"y": 0.7}, "w": {"v": 0.2}}
        union = self.core.union(a, b)
        self.assertAlmostEqual(union["x"]["y"], 0.7)
        intersection = self.core.intersection(a, b)
        self.assertEqual(intersection, {"x": {"y": 0.4}})
        self.assertEqual(
            self.core.converse(a), {"y": {"x": 0.4}, "z": {"x": 0.9}}
        )

    def test_entropy_and_stats(self) -> None:
        entropy = self.core.entropy("ja", "犬")
        expected = -(0.8 * math.log(0.8) + 0.2 * math.log(0.2))
        self.assertAlmostEqual(entropy, expected, places=9)
        self.assertIsNone(self.core.entropy("xx", "unknown"))
        stats = self.core.stats()
        self.assertEqual(stats["protocol"], "induced-langcore-v1")
        self.assertEqual(stats["concepts"], 5)
        self.assertEqual(stats["languages"], 4)
        self.assertEqual(stats["relations"], 3)


class ShippedArtifactTests(unittest.TestCase):
    """Data contract for the distributable artifact, when it is present."""

    FIXTURE = (
        Path(__file__).resolve().parents[2]
        / "fixtures"
        / "induced"
        / "induced-v1.jsonl.gz"
    )

    @classmethod
    def setUpClass(cls) -> None:
        if not cls.FIXTURE.is_file():
            raise unittest.SkipTest(f"missing artifact: {cls.FIXTURE}")
        cls.core = InducedCore.from_path(cls.FIXTURE)

    def test_scale_and_language_neutral_ids(self) -> None:
        stats = self.core.stats()
        self.assertEqual(stats["protocol"], "induced-langcore-v1")
        self.assertGreaterEqual(stats["concepts"], 100_000)
        self.assertGreaterEqual(stats["surfaces"], 1_000_000)
        self.assertGreaterEqual(stats["languages"], 30)
        bad = [cid for cid in self.core.concepts if not cid.startswith("ili:")]
        self.assertEqual(bad[:5], [])

    def test_degrees_are_normalised(self) -> None:
        for lang, surface in list(
            (key for key in self.core._membership if key[0] in {"ja", "es", "zh"})
        )[:2000]:
            rows = self.core.membership(lang, surface)
            self.assertTrue(rows)
            self.assertAlmostEqual(rows[0].degree, 1.0, places=6)
            for row in rows:
                self.assertGreaterEqual(row.degree, 0.0)
                self.assertLessEqual(row.degree, 1.0 + 1e-9)
                self.assertGreater(row.support, 0.0)

    def test_cross_lingual_dog_agreement(self) -> None:
        tops = {
            lang: self.core.best(lang, surface).concept_id
            for lang, surface in (
                ("ja", "犬"),
                ("es", "perro"),
                ("fr", "chien"),
                ("de", "Hund"),
                ("ru", "собака"),
            )
        }
        self.assertEqual(len(set(tops.values())), 1, tops)

    def test_abstains_for_unseen_surface(self) -> None:
        self.assertEqual(self.core.membership("ja", "これは存在しない"), [])


if __name__ == "__main__":
    unittest.main()
