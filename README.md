# Universal Language Core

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
| `universal_language_core/sources/` | seed, CLDR, Wikidata builders + UD surface audit |
| `universal_language_core/adapters/` | thin Boost-facing adapter + `langcore-v1` JSON protocol / sidecar |
| `fixtures/langcore/` | built fixture + vendored seed |
| `reports/langcore/` | generated build / selftest / surface-audit evidence |

`universal_language_core` is the canonical package. A thin `langcore/` shim
re-exports the old import path, and the `langcore-v1` protocol id plus the
`fixtures/langcore/` artifact path are intentionally unchanged for
compatibility.

15 languages: `en zh ja de fr es ru ar ko hi pt it nl pl tr`.

---

## Quickstart

Python 3.10+ only, standard library, no third-party dependencies.

```bash
# rebuild the fixture (seed + CLDR + Wikidata, cached)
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

See `docs/LANGUAGE_CORE_ALGEBRA.md` for the full protocol table, the design
rationale, and the Boost integration proposal.

---

## Measured state (reference build)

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

---

## Data sources and licensing

Code in this repository is proprietary (see `LICENSE`). Bundled data keeps its
own upstream terms; see `NOTICE`:

* CLDR JSON — Unicode License v3
* Wikidata — CC0 1.0
* Universal Dependencies — CC BY-SA 4.0 / per-treebank
* Seed vocabulary — originated from the Valhalla repository

The built fixture bundles CLDR and Wikidata labels, so `NOTICE` must travel
with it.

---

## Status

Reference Python implementation. The inf-vein consumer integrates concept
evidence and scoped distinctions through its shared SDK/HTTP runtime. Live-model
quality has not been remeasured. The Rust (`hub-f64`) port has not been started;
the older sidecar/closed-policy options remain proposals, not the deployed shape.
