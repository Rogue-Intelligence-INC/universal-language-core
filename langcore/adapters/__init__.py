"""Adapters that make the language core usable without touching the engine.

The adapter is intentionally additive: it reads the core fixture and answers
bounded questions (resolve / scan / consistency).  It does not replace Fate,
does not rank, and does not decide whether to speak.  It only produces
candidate canonical ids and a consistency verdict that a caller may use as one
more gate.
"""

from .boost import BoostLanguageAdapter, QueryResolution, AnswerConsistency

__all__ = ["BoostLanguageAdapter", "QueryResolution", "AnswerConsistency"]
