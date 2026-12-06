"""Compatibility shim: see ``universal_language_core.build``."""

from universal_language_core.build import *  # noqa: F401,F403
from universal_language_core.build import main

if __name__ == "__main__":
    raise SystemExit(main())