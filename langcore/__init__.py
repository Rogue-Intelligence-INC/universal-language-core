"""Compatibility shim for the renamed package.

The project is now ``universal_language_core``.  This package keeps the old
``langcore`` import path working.  New code should import the real package.
"""

from universal_language_core import *  # noqa: F401,F403
from universal_language_core import PROTOCOL, __all__ as _core_all

__all__ = list(_core_all)