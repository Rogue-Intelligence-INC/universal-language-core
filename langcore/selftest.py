"""Compatibility shim: see ``universal_language_core.selftest``."""

from universal_language_core.selftest import *  # noqa: F401,F403
from universal_language_core.selftest import main

if __name__ == "__main__":
    raise SystemExit(main())