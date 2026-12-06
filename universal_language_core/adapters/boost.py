"""Boost-facing adapter.

Where this would plug in (when Boost access is approved):

* ``valhalla_server/answer_policy.py`` — add one closed policy branch,
  mirroring ``fate_field.py`` / ``fate_field_grasp.py``;
* ``valhalla_server/internal.py`` ``chat_config()`` — thread one feature flag;
* no change to Fate, no change to the transformer, no new authority.

The adapter itself is pure Python and can also be run as a local HTTP sidecar
(``python -m universal_language_core.adapters.protocol --serve``) so Boost can call it without
a code change.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from ..core import LanguageCore, TextResolution
from ..algebra import ConceptSet


@dataclass(frozen=True)
class QueryResolution:
    language: str
    text: str
    concept_ids: tuple[str, ...]
    weak_concept_ids: tuple[str, ...]
    mentions: tuple[dict, ...]
    ambiguous: tuple[dict, ...]
    coverage: float

    @property
    def grounded(self) -> bool:
        return bool(self.concept_ids)

    def to_dict(self) -> dict:
        return {
            "language": self.language,
            "text": self.text,
            "concept_ids": list(self.concept_ids),
            "weak_concept_ids": list(self.weak_concept_ids),
            "mentions": list(self.mentions),
            "ambiguous": list(self.ambiguous),
            "coverage": round(self.coverage, 4),
            "grounded": self.grounded,
        }


@dataclass(frozen=True)
class AnswerConsistency:
    ok: bool
    reason: str
    question_ids: tuple[str, ...]
    answer_ids: tuple[str, ...]
    shared: tuple[str, ...]
    should_abstain: bool

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "reason": self.reason,
            "question_ids": list(self.question_ids),
            "answer_ids": list(self.answer_ids),
            "shared": list(self.shared),
            "should_abstain": self.should_abstain,
        }


class BoostLanguageAdapter:
    def __init__(self, core: LanguageCore) -> None:
        self.core = core

    # -- query side ------------------------------------------------------
    def resolve_query(self, lang: str, text: str) -> QueryResolution:
        res = self.core.scan(lang, text)
        return QueryResolution(
            language=lang,
            text=text,
            concept_ids=res.concept_ids,
            weak_concept_ids=res.weak_concept_ids,
            mentions=tuple(m.to_dict() for m in res.mentions),
            ambiguous=tuple(m.to_dict() for m in res.ambiguous),
            coverage=res.coverage,
        )

    def resolve_surface(self, lang: str, surface: str) -> ConceptSet:
        return self.core.resolve(lang, surface)

    # -- answer side -----------------------------------------------------
    def check_answer(
        self,
        lang: str,
        question: str,
        answer: str,
        answer_lang: str | None = None,
    ) -> AnswerConsistency:
        """Cross-language consistency gate.

        ``lang`` is the question language; ``answer_lang`` defaults to it.  The
        comparison is on canonical ids, so a Chinese question and an English
        answer can still be checked for shared concepts.
        """
        answer_lang = answer_lang or lang
        q = self.core.scan(lang, question)
        a = self.core.scan(answer_lang, answer)
        q_ids = set(q.concept_ids)
        a_ids = set(a.concept_ids)
        shared = tuple(sorted(q_ids & a_ids))
        if not q_ids:
            return AnswerConsistency(
                ok=False,
                reason="question_not_grounded",
                question_ids=tuple(sorted(q_ids)),
                answer_ids=tuple(sorted(a_ids)),
                shared=(),
                should_abstain=False,
            )
        if not a_ids:
            return AnswerConsistency(
                ok=False,
                reason="answer_not_grounded",
                question_ids=tuple(sorted(q_ids)),
                answer_ids=(),
                shared=(),
                should_abstain=True,
            )
        if not shared:
            return AnswerConsistency(
                ok=False,
                reason="no_shared_concept",
                question_ids=tuple(sorted(q_ids)),
                answer_ids=tuple(sorted(a_ids)),
                shared=(),
                should_abstain=True,
            )
        return AnswerConsistency(
            ok=True,
            reason="consistent",
            question_ids=tuple(sorted(q_ids)),
            answer_ids=tuple(sorted(a_ids)),
            shared=shared,
            should_abstain=False,
        )

    # -- rendering -------------------------------------------------------
    def project(self, concept_ids: Iterable[str], lang: str) -> dict[str, tuple[str, ...]]:
        return self.core.project_set(concept_ids, lang)

    def translate_surface(self, from_lang: str, to_lang: str, surface: str) -> str | None:
        cid = self.core.resolve_one(from_lang, surface)
        if cid is None:
            return None
        return self.core.project_one(cid, to_lang)

    def successor_surface(self, lang: str, surface: str) -> str | None:
        cid = self.core.resolve_one(lang, surface)
        if cid is None:
            return None
        nxt = self.core.successor(cid)
        if nxt is None:
            return None
        return self.core.project_one(nxt, lang)
