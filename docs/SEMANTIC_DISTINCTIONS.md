# Identity, usage and scoped state (`distinctions-v1`)

Version 0.2.0 adds reusable distinction records to the language core. It does
not add a natural-language parser, trigger phrases or an answer policy.

The caller supplies semantic candidate sets over source-bound spans. The core
validates the records and computes identity × usage intersected with declared
type relations and typed-slot constraints. An empty input set denotes unknown;
several candidates retain ambiguity. Neither is a negative factual assertion.
A contradictory intersection is reported separately as conflict.

Identity types include entity, literal, attribute, unit, relation, operator and
text. Uses include participant, filter, property, quantity, operation, assertion,
control, background and operand. These are language-independent type contracts,
not strings to detect in a question. A filter argument does not assert that a
matching entity exists. A source operand does not assert its prose is true.

Scopes retain requested/asserted/hypothetical/quoted states and positive/negative
polarity candidates. Every record binds origin, revision, text digest and exact
surface-unit boundaries. Duplicate operators, crossing scopes and cuts through
combining units are rejected. No source interval is silently rewritten.

Scope effects are evaluated on the partition induced by interval boundaries.
Negations multiply only within each cell's active scope chain; two negative
statements in disjoint intervals cannot cancel. A requested actual-positive
event requires every covered cell to have complete, resolved, asserted scopes
and positive composed polarity. A quoted or hypothetical outer scope remains
effective even if an inner statement resembles an ordinary assertion.

```python
from universal_language_core import (
    distinction_frame, couple_distinctions, scope_effect,
)

frame = distinction_frame("X", "document:7", "revision:1",
    nodes=[{"id":"n", "start":0, "end":1,
            "identity":["text"], "usage":["assertion"]}],
    scopes=[{"id":"s", "start":0, "end":1,
             "state":["hypothetical"], "polarity":["positive"]}],
    complete=True)
couple_distinctions(frame)
scope_effect(frame, 0, 1)["actual_positive"]  # False
```

The JSON adapter supports `op: "distinctions"` with text, origin, revision,
nodes, scopes, complete, optional constraints, and an optional target range.
It returns the frame, relation coupling and requested scope effect. Existing
`langcore-v1` concept operations remain separate.

**Authority:** `complete` and semantic labels are caller/model proposals. The
kernel can prove coordinate and relation consistency, not whether a proposed
label correctly interprets arbitrary language. A wrong but internally consistent
proposal still needs independent semantic/source review. No operation grants
emit rights, source permission or arbitrary factual entailment.

The inf-vein consumer uses the API for question-slot coupling, source usage,
and actual-state dependency checks across its shared SDK/HTTP runtime. The old
Boost adapter's shared-concept answer check is not adopted as answer authority.

Validation: `python -m unittest universal_language_core.tests.test_distinctions -q`
passed 7 focused offline tests. No full core regression, live model, external
provider or new language-data download was run for this addition.
