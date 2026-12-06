"""Compatibility shim: see ``universal_language_core.sources.ud``."""

from universal_language_core.sources.ud import *  # noqa: F401,F403
from universal_language_core.sources.ud import main

if __name__ == "__main__":
    raise SystemExit(main())