"""Universal Language Core (reference implementation).

Protocol: ``langcore-v1``

The language core is deliberately small and surface-free at its centre:

* a concept has a stable, language-independent id plus a family/order;
* a *witness* is one observed surface form of a concept in one language,
  together with the source it came from;
* all algebra (resolve / project / union / intersect / difference /
  successor / count / delete / abstain) runs on concept ids only.

Rendering to a language is a separate, replaceable step.  This is what makes
the algebra language-invariant while keeping the surface layer honest.

``langcore-v1`` is the crisp layer.  ``induced-langcore-v1`` is an additive
fuzzy layer: concepts are ILI wordnet synsets, surfaces carry membership
vectors, and the operators form a max-t relation algebra.  The two layers
share normalisation and ids, not semantics.

This package is a reference implementation for the Valhalla incubation body.
It is meant to be ported to ``hub-f64`` (Rust) once the contract is stable.
"""

from .core import LanguageCore
from .identity import Concept, concept_key, normalize_surface, surface_units
from .algebra import ConceptSet
from .witnesses import Witness, WitnessTable
from .distinctions import distinction_frame, replay_distinctions, couple_distinctions, entails_usage, scope_effect
from .induced import InducedCore, Degree, SurfaceHit

__all__ = [
    "LanguageCore",
    "InducedCore",
    "Degree",
    "SurfaceHit",
    "Concept",
    "ConceptSet",
    "Witness",
    "WitnessTable",
    "concept_key",
    "normalize_surface",
    "surface_units",
    "PROTOCOL",
    "__version__",
    "distinction_frame", "replay_distinctions", "couple_distinctions", "entails_usage", "scope_effect",
]

PROTOCOL = "langcore-v1"
__version__ = '0.5.0'
