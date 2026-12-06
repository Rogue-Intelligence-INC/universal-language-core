"""Data sources for the language core.

Every source returns a :class:`BuildResult` and records provenance.  Nothing
here writes into the Valhalla core; the builder only reads remote data into a
local cache and produces a ``langcore-v1`` JSON fixture.
"""

from __future__ import annotations

import json
import os
import tempfile
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from ..identity import Concept
from ..witnesses import Witness

USER_AGENT = "valhalla-language-core/1.0 (+https://github.com/Rogue-Intelligence-INC/Valhalla)"


@dataclass
class BuildResult:
    concepts: list[Concept] = field(default_factory=list)
    witnesses: list[Witness] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
    unresolved: list[dict[str, Any]] = field(default_factory=list)

    def extend(self, other: "BuildResult") -> None:
        self.concepts.extend(other.concepts)
        self.witnesses.extend(other.witnesses)
        self.warnings.extend(other.warnings)
        self.unresolved.extend(other.unresolved)
        for key, value in other.meta.items():
            if key in self.meta and isinstance(self.meta[key], dict) and isinstance(value, dict):
                self.meta[key].update(value)
            else:
                self.meta[key] = value


def _atomic_write(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def fetch_bytes(
    url: str,
    cache_path: Path,
    *,
    offline: bool = False,
    timeout: int = 120,
    retries: int = 2,
    backoff: float = 1.0,
) -> bytes:
    """Fetch a URL with a local cache.

    A cache hit is always preferred.  ``offline=True`` makes a miss an error
    instead of a network call, so a blocked item is never silently fabricated.

    ``backoff`` is multiplied by the attempt number.  For endpoints that
    aggressively rate-limit (Wikidata), pass a large value; a 429 is treated
    as a reason to wait longer rather than to give up immediately.
    """
    if cache_path.is_file() and cache_path.stat().st_size > 0:
        return cache_path.read_bytes()
    if offline:
        raise FileNotFoundError(f"offline and not cached: {url}")
    last: Exception | None = None
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = resp.read()
            if not data:
                raise ValueError(f"empty response: {url}")
            _atomic_write(cache_path, data)
            return data
        except Exception as exc:  # noqa: BLE001 - recorded, then retried
            last = exc
            if attempt < retries:
                delay = backoff * (attempt + 1)
                if getattr(exc, "code", None) == 429:
                    delay = max(delay, 30.0 * (attempt + 1))
                time.sleep(delay)
    raise RuntimeError(f"fetch failed: {url}: {last}")


def fetch_json(
    url: str,
    cache_path: Path,
    *,
    offline: bool = False,
    timeout: int = 120,
    retries: int = 2,
    backoff: float = 1.0,
) -> Any:
    return json.loads(
        fetch_bytes(
            url,
            cache_path,
            offline=offline,
            timeout=timeout,
            retries=retries,
            backoff=backoff,
        ).decode("utf-8")
    )


def fetch_text(
    url: str,
    cache_path: Path,
    *,
    offline: bool = False,
    timeout: int = 180,
) -> str:
    return fetch_bytes(url, cache_path, offline=offline, timeout=timeout).decode("utf-8")
