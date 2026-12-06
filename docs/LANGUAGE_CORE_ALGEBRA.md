# Universal Language Core — Algebra (`langcore-v1`)

Status: reference implementation; the inf-vein consumer now integrates the Python
core across SDK/HTTP. Version 0.2 adds [scoped distinctions](SEMANTIC_DISTINCTIONS.md).
Protocol id: `langcore-v1`. Fixture: `fixtures/langcore/langcore-v1.json`.

This document describes the language core that lives in this repository. It is
a small, testable reference implementation. It does **not** modify Fate, the
transformer, retrieval, or any production path. Where it would plug into Boost
is described at the end, as a proposal.

---

## 1. The one idea

Split a language into two layers:

| Layer | Content | Used for |
| --- | --- | --- |
| **Concept** | opaque, language-free id + family/order | all algebra: resolve / project / union / intersect / difference / successor / count / delete / abstain |
| **Witness** | one observed surface form of a concept in one language, plus source | the only place text lives; an *address*, never an authority |

The canonical id is never derived from a surface string, a text hash, or a
language name. Text is only a way to *address* a concept; it never decides
which concept is present in the algebra. This is what makes the algebra
language-invariant.

```
concept:  seed:color:blue      (same id in every language)
witness:  en "blue"  zh "蓝色"  ja "青"  hi "नीला" ...
```

Projection (`concept -> surfaces`) is a separate, replaceable rendering step.
It is never used backwards to authorise an answer.

---

## 2. Canonical ids currently in the fixture

| Prefix | Example | Family | Ordered / cyclic |
| --- | --- | --- | --- |
| `seed:number:{n}` | `seed:number:3` | numbers | ordered, terminal |
| `seed:color:{en}` | `seed:color:blue` | colors | unordered |
| `cldr:month:{1..12}` | `cldr:month:1` | months | ordered, cyclic |
| `cldr:weekday:{0..6}` | `cldr:weekday:0` | weekdays | ordered, cyclic |
| `cldr:territory:{code}` | `cldr:territory:ZA` | territories | unordered |
| `cldr:language:{code}` | `cldr:language:en` | languages | unordered |
| `cldr:unit:{unit}` | `cldr:unit:duration-day` | units | unordered |
| `wd:{QID}` | `wd:Q89` | basic | unordered |

`ordinal` inside an ordered family drives `successor` / `predecessor`;
`cyclic` decides whether the last element wraps to the first.

A cross-source merge attaches independent witnesses to the **same** id: CLDR
months and Wikidata `January` both land on `cldr:month:1`; seed `blue` and
Wikidata `Q1088` both land on `seed:color:blue`.

---

## 3. Algebra

All operations are defined on ids. `ConceptSet` is a frozen set of ids.

```python
core.resolve("zh", "蓝色")            # ConceptSet({"seed:color:blue"})
core.resolve_one("zh", "蓝色")        # "seed:color:blue"  or None on miss/ambiguity
core.project("seed:color:blue", "ja") # ("青", ...)   surfaces, not identity
core.project_one("seed:color:blue", "ja")  # "青"

core.successor("cldr:month:12")       # "cldr:month:1"  (cyclic)
core.successor("seed:number:10")      # None           (terminal)
core.count()                          # number of concepts
core.count(ids)                       # size of a set

a | b, a & b, a - b, a ^ b            # union / intersect / difference / symdiff
core.delete_concept("seed:color:blue")  # -> snapshot; core.restore(snapshot)
```

### Abstain rules (deliberate, not failures)

* **Unknown surface** -> `resolve` empty, `resolve_one` `None`.
* **Ambiguous surface** (one surface, two concepts in one language) ->
  `resolve_one` `None`; both ids returned by `resolve`.
* **No concept in a language** -> `project` empty tuple. Coverage reports it;
  nothing is invented.
* **Single Han character inside a compound** -> *weak* mention, reported
  separately, never strong-authorising (see §5).

These map onto the existing Fate gate vocabulary (`emit` / `abstain` /
`defer` in `docs/FATE_OUTPUT_GATE.md`): the core can only ever *abstain* or
*hand evidence to* the gate. It cannot emit.

---

## 4. Resolve is conservative

`WitnessTable.resolve` normalises for lookup only (NFC + casefold + whitespace
collapse) and returns the set of concepts a surface maps to. `resolve_one`
returns an id **only when exactly one concept matches**. A surface shared by
two concepts makes it abstain rather than guess.

This is the whole safety story for ambiguity. There is no ranking, no
probability, no "best guess".

---

## 5. Surface layer must be lossless

`surface_units` splits text into base character + following combining marks /
joiners. Unicode categories `Mn` (non-spacing), `Mc` (spacing combining), and
`Me` (enclosing) stay attached to their base. This is not cosmetic:

```
तीन  ->  ["ती", "न"]   # correct; the ि and ं/ा marks survive
तन   ->  would be produced if Mc marks were dropped  (wrong)
```

`is_lossless(text)` is `"".join(surface_units(text)) == text`. The fixture's
witnesses are all lossless (see §7). The CLDR / Wikidata surface sets are the
real test: Devanagari and Arabic must not degrade.

### CJK scanning is different

Scripts without spaces (Han, kana, hangul) do not use word boundaries. The
scanner is a deterministic longest-match scan; for Han a **single character**
is only a *strong* match when it is not embedded in a longer Han compound.
Embedded single characters are reported as `weak_mentions` /
`weak_concept_ids` so an adapter can treat them as hints but never as
authorisation. Example:

```
scan("zh", "蓝色的天空里有三只鸟")
  strong: seed:color:blue
  weak:   cldr:unit:duration-day (天), seed:number:3 (三), ...
```

The `scan` step is not a language model and not a tokenizer. It is a bounded,
auditable matcher over the witness index.

---

## 6. Why independent sources are mandatory

Pure algebra **cannot** detect a wrong-but-self-consistent witness. If you swap
`red -> blue` and `blue -> red` in the table, every algebraic check still
passes: round-trip, projection, successor, set algebra are all internally
consistent. Only an independent source, or an external verifier, catches it.

This is encoded as a self-test (`wrong_witness_needs_verifier`) and as two
seams:

* `core.audit_agreement()` — compares witnesses from different sources on the
  same `(concept, language)`. It reports `same_surface`, `synonym_or_variant`,
  and `conflicts`. A conflict is a witness that resolves to a *different*
  concept.
* `core.verify_external(rows)` — checks `{concept_id, lang, surface}` rows
  against the core. This is the LLM-nominator seam: **the model proposes, the
  core authorises.** The model is never the authority.

Current fixture agreement (15 languages, 3 sources):

```
concepts_with_multiple_sources = 384
same_surface                   = 326
synonym_or_variant             = 58
conflicts                      = 0
```

`synonym_or_variant` is expected and healthy: `zh` Wikipedia labels are often
traditional while the seed is simplified, and `pt` may be European vs
Brazilian. These are variants on the same id, not contradictions.

---

## 7. Data and measured results

Sources (all parallel, provenance recorded in the fixture under `sources`):

| Source | License | Role |
| --- | --- | --- |
| local seed `common_words.json` | existing repo data | numbers (10 langs), colors (10 langs) — the only truly parallel seed families |
| CLDR JSON | Unicode License v3 | months, weekdays, territories, languages, units (15 langs) |
| Wikidata (`wbgetentities` by enwiki title) | CC0 1.0 | independent labels for months/weekdays/colors + 40 basic concepts |
| Universal Dependencies dev | CC BY-SA 4.0 / per-treebank | **surface audit only**, not a concept source |

UD is not parallel across languages, so it never creates concepts. It is used
for one honest job: measure whether real annotated surface forms are
addressable without loss.

Built fixture: **159 concepts, 2716 witnesses, 15 languages**.

Per-family (concepts / witnesses / languages):

```
basic        40 /  597 / 15
colors       10 /  249 / 15
languages    30 /  450 / 15
months       12 /  360 / 15
numbers      10 /  100 / 10
territories  30 /  450 / 15
units        20 /  300 / 15
weekdays      7 /  210 / 15
```

Known coverage gaps (reported, not fabricated):

* `zh` / `ko` / `hi` are missing `wd:Q11748378` (cow) — the resolved entity had
  no label in those languages.
* `pt` / `it` / `nl` / `pl` / `tr` are missing `seed:number:*` — the seed file
  has no numbers for them. They are covered by CLDR/Wikidata everywhere else.

Surface audit (UD dev split, 15 languages, 325,314 tokens):

```
surface_lossless_ratio = 1.000
ascii_exact_ratio      = 0.475
ascii_partial_ratio    = 0.570
```

`surface_lossless = 1.0` across all 15 languages, including Devanagari, Arabic,
Cyrillic, Han, kana, and hangul. The ASCII ratios document why a naive
`is_alphanumeric()` fragmenter (the current `native_qa.rs` behaviour) drops
roughly half of real tokens: it only keeps runs of ASCII letters/digits.

Self-test (`reports/langcore/selftest-v1.json`), 12/12 checks:

```
surface_round_trip                 2332/2332
cross_language_projection         16056/16056
set_algebra_invariance              260/260
successor_invariance                375/375
delete_all_languages                  2/2
abstain_unknown_surface              20/20
abstain_ambiguous_surface             2/2
cross_language_consistency_gate       3/3
surface_lossless                   2716/2716
cross_source_agreement                1/1
wrong_witness_needs_verifier          3/3
cjk_single_han_weak_match             3/3
```

---

## 8. JSON protocol (`langcore-v1`)

Two interchangeable surfaces: an in-process Python API and a JSON request /
response protocol. The JSON form is what a non-Python caller (Boost, `hub-f64`)
would use.

### Requests

Every request is one object with an `op`. Response is
`{"protocol":"langcore-v1","ok":bool,"op":...,"result"|"error":...}`.

| op | request fields | result |
| --- | --- | --- |
| `health` | — | concept/witness/language counts |
| `resolve` | `lang`, `surface` | `concept_ids`, `unique`, `abstained` |
| `project` | `concept_id`, `languages?` | `label`, `surfaces` per language |
| `scan` | `lang`, `text`, `allow_single_han?` | full `TextResolution` (mentions, weak, coverage) |
| `translate` | `lang`, `surface`, `to_lang` | `concept_id`, `surface`, `surfaces` |
| `successor` / `predecessor` | `concept_id` | next / previous id or `null` |
| `count` | `ids?` | count |
| `set` | `a`, `b`, `set_op` (`union`/`intersection`/`difference`/`symmetric_difference`) | `ids`, `count` |
| `verify` | `rows[]` | `accepted`, `rejected`, `accuracy` |
| `coverage` | — | per-language coverage |
| `agreement` | — | cross-source agreement report |
| `surface` | `lang?` | lossless audit |
| `stats` | — | full stats |

### Running it

```bash
# one-shot: read a UTF-8 request file, print a UTF-8 JSON response
python -m universal_language_core.adapters.protocol --request req.json

# local read-only sidecar (no authority to emit)
python -m universal_language_core.adapters.protocol --serve --port 8790
#   GET  /health
#   POST /langcore   {"op":"resolve","lang":"zh","surface":"蓝色"}
```

The sidecar has no authority to emit an answer. It resolves surfaces to ids,
projects ids back to surfaces, and checks consistency. Fate remains the sole
decision authority.

---

## 9. Boost integration (proposal, not yet applied)

The adapter (`universal_language_core/adapters/boost.py`) is deliberately thin and additive.
It exposes only bounded questions:

* `resolve_query(lang, text) -> QueryResolution`
* `check_answer(lang, question, answer, answer_lang=?) -> AnswerConsistency`
  — cross-language consistency on canonical ids; sets `should_abstain` when
  the answer shares no concept with the question. This is **additional
  evidence**, never a replacement for Fate's fog-of-war gate.
* `translate_surface` / `successor_surface` — convenience projections.

If and when Boost access is approved, the minimal seam is:

1. `valhalla_server/answer_policy.py` — one closed policy branch mirroring the
   existing `fate_field*` branches; it calls the adapter, gets a consistency
   verdict, and passes it as one more gate into the existing decision.
2. `valhalla_server/internal.py` `chat_config()` — one feature flag to enable
   the branch.
3. No change to Fate, no change to the transformer. The sidecar path
   (`--serve`) lets Boost call it with **zero** code change while the
   contract is being validated.

Not applied: the integration shape is still an open decision (switch-branch vs
API-only vs retrieval-time use). This document proposes; it does not decide.

---

## 10. Layout

```
universal_language_core/
  __init__.py          public exports
  identity.py          canonical ids, normalize_surface, surface_units, is_lossless
  witnesses.py         Witness + WitnessTable (only place text lives)
  algebra.py           ConceptSet (ids only)
  core.py              LanguageCore: resolve/project/algebra/scan/audit/verify
  build.py             builds the fixture from sources
  selftest.py          invariance + boundary self-test
  sources/
    __init__.py        BuildResult, cached fetch with backoff
    seed.py            local common_words.json
    cldr.py            CLDR months/weekdays/territories/languages/units
    wikidata.py        independent labels + basic concepts
    ud.py              UD surface audit (not a concept source)
  adapters/
    boost.py           thin Boost-facing adapter
    protocol.py        langcore-v1 JSON + optional sidecar
  tests/test_core.py
langcore/            compatibility shim (re-exports universal_language_core)
fixtures/langcore/langcore-v1.json
fixtures/langcore/seed_common_words.json
reports/langcore/build-v1.json
reports/langcore/selftest-v1.json
reports/langcore/surface-audit-v1.json
```

## 11. Reproduce

```bash
python -m universal_language_core.build                 # seed + CLDR + Wikidata (cached)
python -m universal_language_core.build --no-wikidata    # seed + CLDR only
python -m universal_language_core.build --offline        # cache only, no network

python -m universal_language_core.sources.ud             # UD surface audit (cached)
python -m universal_language_core.selftest               # invariance self-test
python -m unittest universal_language_core.tests.test_core
```

All output is additive: fixture + reports only. Nothing is written into the
Valhalla core, Boost, or `hub-f64`.

## 12. Not done / still blocked

* Python inf-vein wiring is applied; live-model effects are not yet measured.
* `hub-f64` (Rust) port not started — this is the reference implementation.
* Wikidata requests are rate-limited; the builder caches aggressively and
  treats a 429 as a reason to wait, not to fabricate. Cache lives in
  `.cache/` (gitignored).
* UD provides surface coverage, not concept parallelism. It cannot validate
  meaning, only addressability and script losslessness.
* The `wd:Q11748378` (cow) missing labels and the `pt/it/nl/pl/tr` number gap
  are reported in coverage, not filled by guessing.
