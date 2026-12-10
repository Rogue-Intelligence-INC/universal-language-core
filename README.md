# Universal Language Core

**0.5.0 induced fuzzy layer:** a second, additive graph learned from OMW
English, ConceptNet 5.7 and Wiktionary: **117,659 ILI concepts, 2,052,304
surfaces, 42 languages, 5,601,044 graded memberships and 893,065 typed
relations**. Concepts are wordnet synsets, not hand-written labels; a surface
carries a membership vector, and the operator layer is a real fuzzy relation
algebra. On held-out OMW wordnets, top-1 is **80.0%** on covered lemmas.
See [induced layer notes](docs/INDUCED_20261210.md).

**0.4.0 refinement:** 30 CLDR languages, 429 concepts and 22,670 witnesses, of which 9,540 are lower-confidence Wikidata aliases. The build keeps 324 cross-concept homonyms and reports them instead of dropping a source. Surface coverage on local UD dev is stated honestly (4.2% of all tokens, 7.8% of content tokens). See [refinement notes](docs/REFINEMENT_20261210.md).

**0.3.0 materials build:** source-bound grammar candidates from UD r2.17 English-EWT, Chinese-GSD and German-GSD training splits; package-resident fixture and inherited source data licenses. Runtime candidates are not a dependency parse or fact permission. See [materials, tests and limits](docs/GRAMMAR_MATERIALS_20261209.md). The older reference-build figures below are historical.

**0.2.0:** identity/use candidate coupling and source-bound state/scope algebra
are available through `distinctions-v1`. The inf-vein SDK/HTTP consumer is wired;
validation is scoped and offline. The kernel does not infer arbitrary language
meaning or grant answer authority. [API and boundaries](docs/SEMANTIC_DISTINCTIONS.md).

A small, testable **language-invariant concept algebra** with per-language
surface witnesses. The reference implementation is the `universal_language_core` Python
package. Extracted as a standalone module from the Valhalla unified-core
incubation.

The whole idea in one line: **concepts have opaque, language-free ids; text is
only a witness that addresses a concept, never the authority over identity.**

```
concept:  seed:color:blue          (same id in every language)
witness:  en "blue"  zh "蓝色"  ja "青"  hi "नीला" ...
```

All algebra runs on ids. Rendering back to a language is a separate,
replaceable projection step.

---

## What is in the box

| Piece | Purpose |
| --- | --- |
| `universal_language_core/identity.py` | canonical ids, lookup normalisation (NFC + casefold), lossless `surface_units` |
| `universal_language_core/witnesses.py` | `Witness` / `WitnessTable` — the only place text lives |
| `universal_language_core/algebra.py` | `ConceptSet` — union / intersection / difference / symmetric difference |
| `universal_language_core/core.py` | `LanguageCore` — resolve / project / successor / count / delete / scan / audit / verify |
| `universal_language_core/induced.py` | `InducedCore` — fuzzy membership vectors + max-t relation algebra |
| `universal_language_core/sources/` | seed, CLDR, Wikidata and induced-graph builders + UD surface audit |
| `universal_language_core/adapters/` | thin Boost-facing adapter + `langcore-v1` JSON protocol / sidecar |
| `fixtures/langcore/` | built crisp fixture + vendored seed |
| `fixtures/induced/` | induced fuzzy graph + manifest (57.6 MB, gzip) |
| `reports/langcore/` | generated build / self-test / audit / induced-eval evidence |

`universal_language_core` is the canonical package. A thin `langcore/` shim
re-exports the old import path, and the `langcore-v1` protocol id plus the
`fixtures/langcore/` artifact path are intentionally unchanged for
compatibility.

30 languages: `en zh ja de fr es ru ar ko hi pt it nl pl tr sv da fi el he fa ur th vi id ms cs ro hu uk`.

---

## Quickstart

Python 3.10+ only, standard library, no third-party dependencies.

```bash
# rebuild the fixture (seed + CLDR + Wikidata incl. the curated bulk set, cached)
python -m universal_language_core.build

# offline rebuild from cache only
python -m universal_language_core.build --offline

# run the invariance / boundary self-test
python -m universal_language_core.selftest

# unit tests
python -m unittest discover -s universal_language_core/tests -t .
```

Use it in code:

```python
import json
from universal_language_core import LanguageCore

doc = json.load(open("fixtures/langcore/langcore-v1.json", encoding="utf-8"))
core = LanguageCore.from_dict(doc)

core.resolve("zh", "蓝色")             # ConceptSet({'seed:color:blue'})
core.resolve_one("zh", "蓝色")         # 'seed:color:blue'
core.project("seed:color:blue", "ja")  # ('青', ...)
core.successor("cldr:month:12")        # 'cldr:month:1'  (cyclic)
core.successor("seed:number:10")       # None            (terminal)
```

JSON protocol / local read-only sidecar:

```bash
python -m universal_language_core.adapters.protocol --request req.json
python -m universal_language_core.adapters.protocol --serve --port 8790
#   GET  /health
#   POST /langcore   {"op":"resolve","lang":"zh","surface":"蓝色"}
```

Induced fuzzy layer:

```python
from universal_language_core import InducedCore

Graph = InducedCore.from_path("fixtures/induced/induced-v1.jsonl.gz")

Graph.membership("ja", "犬", top_k=3)
# [Degree('ili:i46360', 1.0, 3.41), Degree('ili:i13851', 0.587, 2.0), ...]

Graph.membership("xx", "unknown")          # []  (abstain)
Graph.surfaces("ili:i46360", top_k=5)      # inverse index with degrees
Graph.relations("ili:i46360", rel="hypernym")

hypernym = Graph.relation_matrix("hypernym")
Graph.compose(a, b)                        # max-product composition
Graph.closure(hypernym)                    # reflexive-transitive closure
Graph.image(vector, hypernym)              # apply relation to a fuzzy vector
Graph.path_degree("ili:i46360", "ili:i35545", rel="hypernym")
```

See `docs/LANGUAGE_CORE_ALGEBRA.md` for the full protocol table, the design
rationale, and the Boost integration proposal, and
`docs/INDUCED_20261210.md` for the induced layer's method, evaluation and
licensing boundaries.

---

## Measured state (0.5.0 induced layer)

The induced artifact is built only from OMW English, ConceptNet and kaikki,
and stores no rows from the held-out wordnets:

* **117,659 ILI concepts**, **2,052,304 surfaces**, **42 languages**,
  **5,601,044 graded memberships**, **893,065 typed relations**
  (285,348 WordNet lattice edges plus ConceptNet semantic projections).
* Membership is a vector, not a label: mean entropy 0.701, mean top share
  0.708, support p50 = 2 / p90 = 6 on a 200k sample.
* Held-out OMW evaluation: coverage 66.4%, top-1 **80.0%** on covered lemmas,
  top-5 above 95% for most high-coverage languages. Coverage varies honestly
  (`fr` 93.9%, `ja` 90.8%, `zh` 27.6%, `ar` 18.7%).
* Fuzzy-algebra checks pass on the shipped graph: associative max-product
  composition, reflexive closure in `[0,1]`, monotone relation image.
* Reference runtime: ~18 s to load, 1.82 GB RSS (2.43 GB with the lazy
  reverse index); `membership()` is a sub-microsecond lookup. The artifact is
  a read-only structure layer, loaded once per worker.
* Artifact: 57,606,543 bytes,
  `sha256=ac51a44bad54cb3f08f2381d4f2149a721ea9dac48109226bba964a1c8a73887`.

The 0.4.0 crisp fixture is not modified by this layer. Its counts follow.

## Measured state (0.4.0 refinement)

Built fixture: **429 concepts, 22,670 witnesses, 30 languages, 3 witness sources**
(`seed`, `cldr`, `wikidata`; the bulk Wikidata source records its own provenance
under `sources.wikidata_bulk`).

* **+270 concepts** resolved from 307 curated Wikidata CC0 entities (body,
  kinship, animals, nature, food, time, places, transport, technology,
  clothing, abstract, actions). 37 titles merge into existing `wd:` ids by QID
  instead of duplicating.
* **+15 languages** via CLDR (`sv da fi el he fa ur th vi id ms cs ro hu uk`).
* **9,540 aliases** are stored with `note="alias"` and confidence `0.75`.
  `resolve(..., min_confidence=1.0)` restricts lookup to primary labels.
* **324 reported homonyms** (for example `tr` *Pazar* Sunday/marketplace,
  `id` *Minggu* Sunday/week, `fa` *مه* May/fog). `resolve_one` abstains; no
  source is silently deleted to make the table look unique.
* **Grammar layer preserved**: 8,506 profiles from UD r2.17 en/zh/de train,
  same material id `72a96b1e…`, 81,931 rows.
* Cross-source agreement: 669 concepts witnessed by more than one source,
  0 conflicts.
* Self-test: **12/12** — surface round-trip 12,467/12,467, cross-language
  projection 177,928/177,928, set algebra 500/500, successor 660/660, surface
  losslessness 22,670/22,670.
* Local UD dev surface audit (en/zh/de/hi, 85,509 tokens): literal token hit
  **4.2%**, content-token hit **7.8%**, frozen grammar-material form hit
  **91.2%**. Addressability only, not semantic accuracy.

The older 15-language reference-build figures are kept below for history.

Built fixture: **159 concepts, 2716 witnesses, 15 languages, 3 sources**.

Self-test: **12/12 checks** — surface round-trip 2332/2332, cross-language
projection 16056/16056, set algebra 260/260, successor 375/375, plus
abstain / delete / verifier / CJK boundary checks.

Universal Dependencies surface audit (15 languages, 325,314 tokens):
**surface losslessness = 1.000** across Latin, Cyrillic, Arabic, Devanagari,
Han, kana, and hangul. The same audit shows a naive `is_alphanumeric()`
fragmenter only keeps ~47.5% of real tokens exactly — which is why the surface
layer must be script-aware.

Cross-source agreement: 384 concepts witnessed by >1 source, 0 conflicts
(variants such as simplified vs traditional Chinese are reported separately,
not treated as contradictions).

---

## Honest boundaries

* **No emit authority.** The core can resolve, project, and abstain. It never
  decides to speak. A decision gate (Fate) remains the authority.
* **Pure algebra cannot detect a wrong-but-self-consistent witness.** Swap
  `red`/`blue` in the table and every algebraic check still passes. Only an
  independent source or an external verifier catches it. That is why
  `audit_agreement()` and `verify_external()` exist: *the model proposes, the
  core authorises.*
* **`scan` is a bounded literal matcher, not a model or tokenizer.** No
  stemming, no morphology. For Han, a single character inside a compound is a
  *weak* hint, never strong authorisation.
* **`project_one` picks the first surface in merge order** (seed before CLDR
  before Wikidata). Deterministic for the shipped build, but not a ranking. Use
  `project()` when you need all variants.
* UD is **not** a concept source. It only audits surface addressability and
  script losslessness.

### Known gaps (reported, never fabricated)

* `wd:Q11748378` (cow) has no `zh` / `ko` / `hi` label.
* `pt` / `it` / `nl` / `pl` / `tr` have no `seed:number:*` witnesses because
  the seed file has no numbers for them; CLDR/Wikidata cover the rest.
* `numbers` remains seed-only (10 languages) in 0.4.0. CLDR and Wikidata do not
  expose a comparable 1–10 word list for all 30 locales, so the family is
  reported at 10/30 rather than padded with inferred forms.
* Wikidata aliases are upstream synonym statements, not a curated thesaurus;
  rare or colloquial aliases (e.g. `es` *feetsies*) are kept at confidence 0.75
  so a consumer can exclude them with `min_confidence=1.0`.

---

## Data sources and licensing

Code in this repository is proprietary (see `LICENSE`). Bundled data keeps its
own upstream terms; see `NOTICE`:

* CLDR JSON — Unicode License v3
* Wikidata — CC0 1.0
* Universal Dependencies — CC BY-SA 4.0 / per-treebank
* OMW English / Princeton WordNet 3.0 (including `index.sense` sense counts) —
  WordNet 3.0 license
* ConceptNet 5.7 — CC BY-SA 4.0
* kaikki.org / Wiktionary — CC BY-SA 3.0
* Seed vocabulary — originated from the Valhalla repository

Both fixtures bundle derived labels/translations, so `NOTICE` must travel with
them. Other OMW wordnets are used for local evaluation only and are not
redistributed; Hindi-HDTB (CC BY-NC-SA 4.0) is excluded from any
redistributable artifact.

---

## Status

Reference Python implementation. The inf-vein consumer integrates concept
evidence and scoped distinctions through its shared SDK/HTTP runtime. The
induced layer is a deterministic structure/middleware layer, not a small-model
API and not an answer authority. Live-model quality has not been remeasured.
The Rust (`hub-f64`) port has not been started; the older sidecar/closed-policy
options remain proposals, not the deployed shape. Not yet verified on this
machine: installed-wheel import, a live 14B runtime, macOS packaging, and the
Rust port.
