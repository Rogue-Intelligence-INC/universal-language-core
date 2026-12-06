"""Compatibility shim: see ``universal_language_core.adapters.protocol``."""

from universal_language_core.adapters.protocol import *  # noqa: F401,F403
from universal_language_core.adapters.protocol import main

if __name__ == "__main__":
    raise SystemExit(main())