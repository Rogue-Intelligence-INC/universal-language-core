# Refinement 2026-12-10 (0.4.0)

This build refines the 0.3.0 language core along two axes that can be verified
offline and reproduced from public sources:

1. **Wider language surface** — 30 locales instead of 15.
2. **Wider concept surface** — 270 new concepts from a curated Wikidata CC0
   set, with bounded aliases, while keeping every reported homonym.

The algebra, the `langcore-v1` protocol id and the frozen grammar material are
unchanged. The build is additive: the 0.3.0 fixture is the base, and no 0.3.0
concept or witness is rewritten.

## What changed

| Metric | 0.3.0 | 0.4.0 | Δ |
| --- | ---: | ---: | ---: |
| Concepts | 159 | 429 | +270 |
| Active witnesses | 2,715 | 22,670 | +19,955 |
| Languages | 15 | 30 | +15 |
| Wikidata bulk entities | — | 307 | new |
| Aliases (confidence 0.75) | — | 9,540 | new |
| Reported homonyms | 0 | 324 | +324 |
| Grammar profiles | 8,506 | 8,506 | 0 |
| Grammar witness rows | 81,931 | 81,931 | 0 |

Fixture: 80,994,704 bytes,
`sha256=e4488ce1be7bb6c9a5a098afc755931502e20387c63cbc91f39739ecdaafb893`.
Grammar material id unchanged:
`72a96b1eb226c70a235a6834e6dd1f78143bf89d201715bc545067bc5a321fcf`.

## Sources

### Wikidata bulk (CC0 1.0)

`sources/wikidata_bulk.py` resolves 307 curated English Wikipedia titles with
`wbgetentities&sites=enwiki`. Four titles that used to be redirects were
normalised to their canonical targets before the final build:

| Requested | Resolved article |
| --- | --- |
| `Egg as food` | `Eggs as food` |
| `Lamp (fixture)` | `Light fixture` |
| `Power (social and political)` | `Power (political science)` |
| `Reading (process)` | `Reading` |

After normalisation **307/307 titles resolve**, producing 307 unique QIDs.
37 of those QIDs already existed in the 0.3.0 fixture (months, weekdays,
colours and the original basic nouns); they merge by `wd:Q…` id instead of
duplicating, leaving 270 net-new concepts.

Each locale keeps at most **4 aliases per concept**, stored as witnesses with
`note="alias"` and `confidence=0.75`. Primary labels keep `confidence=1.0` and
`note="label"`. Single Latin/Cyrillic/Arabic letters, URL-like strings and
disambiguation titles are rejected. The filter is intentionally structural, not
semantic: a consumer that wants only primary labels can call
`resolve(..., min_confidence=1.0)`.

Concept groups and counts:

```
body 29, kinship 16, animals 35, nature 43, food 36, time 17,
places 28, transport 9, technology 21, clothing 12, abstract 39, actions 22
```

### CLDR (Unicode License v3)

`sources/cldr.py` now requests 30 locales. The 15 added locales are
`sv da fi el he fa ur th vi id ms cs ro hu uk`, covering Germanic, Uralic,
Hellenic, Semitic, Iranian, Turkic, Tai, Austroasiatic, Austronesian, Slavic and
Ugric scripts. Months, weekdays, territories, language names and units are
present for all 30 locales.

### Seed (local, Valhalla-originated)

Numbers and the original colour list remain local. The seed covers 10 locales,
so the `numbers` family is 10/30 by design (see limits).

### Universal Dependencies (evaluation only)

The frozen grammar layer from 0.3.0 is carried through untouched. Local UD
material is used to audit *surface addressability* of the new concept table:

```
en dev 25,147 tokens, zh dev 12,665, de dev 12,480, hi dev 35,217
```

Hindi-HDTB is CC BY-NC-SA 4.0. It is read from local material for this audit
only and is never copied into the fixture or the package.

## Results

### Ambiguity is reported, not deleted

The refinement resolves homonyms instead of picking a winner:

* 324 `(language, surface)` keys resolve to more than one concept;
* 162 of them are ambiguous using primary labels alone;
* the rest appear when aliases are counted.

Examples:

| Language | Surface | Concepts |
| --- | --- | --- |
| `tr` | *Pazar* | Sunday / marketplace |
| `id` | *Minggu* | Sunday / week |
| `ru` | *машина* | machine / car |
| `zh` | *米* | metre / rice |
| `ja` | *金* | money / gold |
| `fa` | *مه* | May / fog |

`resolve_one` returns `None` for every one of these. The self-test asserts the
abstention, and `table.ambiguities(min_confidence=1.0)` reports the label-only
subset.

### Self-test

`python -m universal_language_core.selftest` — **12/12 checks**.

| Check | Result |
| --- | --- |
| surface round-trip | 12,467 / 12,467 |
| cross-language projection | 177,928 / 177,928 (93.47% unique) |
| set algebra | 500 / 500 |
| successor | 660 / 660 (99.39% unique) |
| delete / restore | 2 / 2 |
| abstain (unknown) | 20 / 20 |
| abstain (ambiguous) | 2 / 2 |
| consistency gate | 3 / 3 |
| surface losslessness | 22,670 / 22,670 |
| cross-source agreement | 1 / 1 |
| wrong-witness verifier | 3 / 3 |
| CJK weak match | 4 / 4 |

Cross-language invariance is defined as **containment**: the projected surface
must address the same concept in both languages. Uniqueness is a separate,
reported ratio. A homonym such as *Pazar* is allowed; dropping the marketplace
concept to make *Pazar* unique is not.

### Cross-source agreement

```
concepts witnessed by >1 source : 669
same surface                    : 542
synonym or variant              : 127
conflicts                       : 0
```

### UD dev surface audit

`python -m universal_language_core.evaluate_ud --languages en,zh,de,hi`

| Language | Tokens | Literal hit | Content-token hit | Grammar-form hit |
| --- | ---: | ---: | ---: | ---: |
| en | 25,147 | 4.62% | 9.25% | 93.20% |
| zh | 12,665 | 5.83% | 8.83% | 87.88% |
| de | 12,480 | 2.89% | 6.03% | 90.38% |
| hi | 35,217 | 3.79% | 7.06% | — |
| all | 85,509 | 4.20% | 7.83% | 91.16% |

These are *addressability* numbers. A hit means the surface exists in the
concept table; it does not mean the token was used with that sense.

## Reproduction

```bash
# 0.3.0 base fixture is the v0.3.0 tag; the extension is deterministic given
# the cached Wikidata/CLDR JSON.
git checkout v0.3.0 -- fixtures/langcore/langcore-v1.json
python -m universal_language_core.build \
  --base-fixture fixtures/langcore/langcore-v1.json --extend \
  --languages en,zh,ja,de,fr,es,ru,ar,ko,hi,pt,it,nl,pl,tr,sv,da,fi,el,he,fa,ur,th,vi,id,ms,cs,ro,hu,uk \
  --out fixtures/langcore/langcore-v1.json \
  --report reports/langcore/refinement-build-20261210.json \
  --package-data \
  --quarantine D:/inf-vein-editions/language-materials-20261209/quarantine.json

python -m universal_language_core.selftest
python -m unittest discover -s universal_language_core/tests -t .
python -m universal_language_core.evaluate_ud --languages en,zh,de,hi
```

Responses are cached under `.cache/langcore`; `--offline` forces a pure-cache
rebuild, while `--no-wikidata-bulk` skips the new source. `built_at` is a
timestamp, so a byte-identical rebuild requires the reported fixture, not a
fresh clock.

## Limits

* **No semantic accuracy claim.** Coverage counts surfaces; it does not score
  sense selection, parsing or answer quality.
* **Numbers remain seed-only.** The `numbers` family is 10/30. CLDR and
  Wikidata do not expose a comparable 1–10 word list for all 30 locales, so the
  family is reported at 10/30 instead of being padded with inferred forms.
* **Aliases are upstream statements, not a thesaurus.** Some are colloquial or
  derivational (`es` *feetsies*, `de` *Büchl*). They stay at confidence 0.75
  and can be excluded with `min_confidence=1.0`.
* **Coverage is uneven by locale.** Primary-label coverage ranges from 90.68%
  (`ur`) to 100% (`en`); see `stats()["coverage"]`.
* **Hindi material is evaluation-only** and cannot be redistributed.
* **Not verified in this build:** installed-wheel import, real 14B model runs,
  macOS/Windows-specific packaging, and the Rust `hub-f64` port. Those were
  either verified for 0.3.0 or remain proposals.

## Licensing

* CLDR JSON — Unicode License v3
* Wikidata — CC0 1.0
* Universal Dependencies — CC BY-SA 4.0 per treebank; the bundled en/zh/de
  training material keeps its inherited notices. Hindi-HDTB
  (CC BY-NC-SA 4.0) is not bundled.
* Seed vocabulary — originated in the Valhalla repository.

The fixture embeds CLDR and Wikidata surfaces, so `NOTICE` travels with it.

## Files

* `universal_language_core/sources/wikidata_bulk.py` — new source
* `universal_language_core/evaluate_ud.py` — local UD coverage audit
* `universal_language_core/selftest.py` — containment-based invariance checks
* `universal_language_core/witnesses.py` — confidence-aware resolution
* `reports/langcore/refinement-build-20261210.json`
* `reports/langcore/refinement-eval-dev-20261210.json`
* `reports/langcore/refinement-validation-20261210.json`
* `reports/langcore/selftest-v1.json`
