#!/usr/bin/env python3
"""Evaluate lexical surface coverage on local Universal Dependencies material.

This is an *honest* coverage audit, not a semantic-accuracy benchmark:

* every token is looked up by its surface form in one language;
* a hit means the concept table contains that surface, nothing more;
* ambiguity is counted separately because ``resolve_one`` abstains;
* no model, no parser and no answer labels are involved.

The local UD directory is not redistributed.  Hindi-HDTB is evaluated only to
show cross-script coverage; its CC BY-NC-SA material stays out of the kernel.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .core import LanguageCore
from .identity import normalize_surface, surface_units
from .sources.ud import UD_REPOS, parse_conllu

DEFAULT_MATERIALS = Path(
    os.environ.get(
        "ULC_UD_MATERIALS",
        r"D:\inf-vein-editions\language-materials-20261209",
    )
)
DEFAULT_FIXTURE = Path(__file__).resolve().parent / "data" / "langcore-v1.json"
DEFAULT_OUT = (
    Path(__file__).resolve().parents[1]
    / "reports"
    / "langcore"
    / "refinement-eval-20261210.json"
)
DEFAULT_LANGUAGES = ("en", "zh", "de", "hi")
CONTENT_UPOS = frozenset({"NOUN", "PROPN", "VERB", "ADJ", "ADV", "NUM"})


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def evaluate_language(
    core: LanguageCore,
    lang: str,
    *,
    materials: Path,
    split: str,
    max_tokens: int | None,
) -> dict[str, Any]:
    if lang not in UD_REPOS:
        return {"language": lang, "split": split, "status": "no-repo"}
    repo, prefix = UD_REPOS[lang]
    path = materials / lang / f"{prefix}-ud-{split}.conllu"
    if not path.is_file():
        return {
            "language": lang,
            "split": split,
            "status": "missing",
            "path": str(path),
        }

    rows = parse_conllu(path.read_text(encoding="utf-8"))
    if max_tokens:
        rows = rows[:max_tokens]
    if not rows:
        return {"language": lang, "split": split, "status": "empty"}

    tokens = 0
    token_hits = 0
    token_unique = 0
    token_ambiguous = 0
    content_tokens = 0
    content_hits = 0
    grammar_tokens = 0
    grammar_hits = 0
    lossless = 0
    grammar_forms = {
        normalize_surface(row["surface"])
        for row in core.grammar.get("witnesses", ())
        if row.get("language") == lang
    }
    forms: dict[str, tuple[str, ...]] = {}
    for form, upos in rows:
        if not form:
            continue
        tokens += 1
        if "".join(surface_units(form)) == form:
            lossless += 1
        key = normalize_surface(form)
        if not key:
            continue
        if key not in forms:
            forms[key] = core.resolve(lang, form)
        hits = forms[key]
        if hits:
            token_hits += 1
            if len(hits) == 1:
                token_unique += 1
            else:
                token_ambiguous += 1
        if upos in CONTENT_UPOS:
            content_tokens += 1
            if hits:
                content_hits += 1
        if grammar_forms:
            grammar_tokens += 1
            if key in grammar_forms:
                grammar_hits += 1

    unique_total = len(forms)
    unique_hit = sum(1 for hits in forms.values() if hits)
    unique_ambiguous = sum(1 for hits in forms.values() if len(hits) > 1)
    concept_ids = {
        cid for hits in forms.values() for cid in hits
    }
    return {
        "language": lang,
        "split": split,
        "status": "ok",
        "path": str(path),
        "sha256": _sha256(path),
        "treebank": repo,
        "tokens": tokens,
        "token_hits": token_hits,
        "token_hit_ratio": round(token_hits / tokens, 4) if tokens else None,
        "token_unique_ratio": round(token_unique / tokens, 4) if tokens else None,
        "token_ambiguous_ratio": round(token_ambiguous / tokens, 4) if tokens else None,
        "content_tokens": content_tokens,
        "content_token_hits": content_hits,
        "content_token_hit_ratio": round(content_hits / content_tokens, 4)
        if content_tokens
        else None,
        "grammar_form_hits": grammar_hits if grammar_tokens else None,
        "grammar_form_hit_ratio": round(grammar_hits / grammar_tokens, 4)
        if grammar_tokens
        else None,
        "unique_forms": unique_total,
        "unique_form_hits": unique_hit,
        "unique_form_hit_ratio": round(unique_hit / unique_total, 4)
        if unique_total
        else None,
        "unique_form_ambiguous": unique_ambiguous,
        "concepts_reached": len(concept_ids),
        "surface_lossless_ratio": round(lossless / tokens, 4) if tokens else None,
    }


def evaluate(
    *,
    fixture: Path,
    materials: Path,
    languages: tuple[str, ...],
    splits: tuple[str, ...],
    max_tokens: int | None = None,
) -> dict[str, Any]:
    raw = Path(fixture).read_bytes()
    core = LanguageCore.from_dict(json.loads(raw.decode("utf-8")))
    per_language: dict[str, dict[str, Any]] = {}
    for lang in languages:
        per_language[lang] = {
            split: evaluate_language(
                core,
                lang,
                materials=Path(materials),
                split=split,
                max_tokens=max_tokens,
            )
            for split in splits
        }

    rows = [
        row
        for lang_rows in per_language.values()
        for row in lang_rows.values()
        if row.get("status") == "ok"
    ]
    tokens = sum(row["tokens"] for row in rows)
    hits = sum(row["token_hits"] for row in rows)
    content_tokens = sum(row.get("content_tokens", 0) for row in rows)
    content_hits = sum(row.get("content_token_hits", 0) for row in rows)
    grammar_rows = [
        row for row in rows if row.get("grammar_form_hit_ratio") is not None
    ]
    grammar_tokens = sum(row["tokens"] for row in grammar_rows)
    grammar_hits = sum(row["grammar_form_hits"] for row in grammar_rows)
    return {
        "protocol": "langcore-ud-eval-v1",
        "generated_at": _now(),
        "fixture": str(fixture),
        "fixture_sha256": hashlib.sha256(raw).hexdigest(),
        "materials": str(materials),
        "splits": list(splits),
        "languages": list(languages),
        "per_language": per_language,
        "summary": {
            "languages_ok": len({row["language"] for row in rows}),
            "tokens": tokens,
            "token_hits": hits,
            "token_hit_ratio": round(hits / tokens, 4) if tokens else None,
            "content_tokens": content_tokens,
            "content_token_hits": content_hits,
            "content_token_hit_ratio": round(content_hits / content_tokens, 4)
            if content_tokens
            else None,
            "grammar_languages": len(grammar_rows),
            "grammar_form_hit_ratio": round(grammar_hits / grammar_tokens, 4)
            if grammar_tokens
            else None,
            "surface_lossless_ratio": round(
                sum(
                    row["surface_lossless_ratio"] * row["tokens"]
                    for row in rows
                    if row.get("surface_lossless_ratio") is not None
                )
                / max(1, tokens),
                4,
            ),
        },
        "authority": "surface_coverage_only_not_semantic_accuracy",
        "limitations": (
            "Token-level literal coverage only. Function words dominate, and a "
            "hit does not prove the correct concept in context. Content tokens "
            "exclude function-word UPOS tags. Grammar-form coverage is the "
            "frozen UD material layer (en/zh/de), not the concept table. "
            "Hindi-HDTB is CC BY-NC-SA 4.0 and is read from local material for "
            "evaluation only; it is not redistributed in the kernel."
        ),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Evaluate language-core surface coverage on local UD")
    ap.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE)
    ap.add_argument("--materials", type=Path, default=DEFAULT_MATERIALS)
    ap.add_argument("--languages", default=",".join(DEFAULT_LANGUAGES))
    ap.add_argument("--splits", default="dev")
    ap.add_argument("--max-tokens", type=int, default=0)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    args = ap.parse_args(argv)

    languages = tuple(
        dict.fromkeys(x.strip() for x in args.languages.split(",") if x.strip())
    )
    splits = tuple(
        dict.fromkeys(x.strip() for x in args.splits.split(",") if x.strip())
    )
    if not languages or not splits:
        ap.error("--languages and --splits must not be empty")

    doc = evaluate(
        fixture=args.fixture,
        materials=args.materials,
        languages=languages,
        splits=splits,
        max_tokens=args.max_tokens or None,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(
        json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    print(f"wrote {args.out}")
    print(json.dumps(doc["summary"], indent=2))
    for lang, rows in doc["per_language"].items():
        for split, row in rows.items():
            if row.get("status") != "ok":
                print(f"  {lang}/{split}: {row.get('status')}")
                continue
            print(
                f"  {lang}/{split}: tokens={row['tokens']:6d} "
                f"hit={row['token_hit_ratio']:.3f} "
                f"content={row['content_token_hit_ratio']} "
                f"grammar={row['grammar_form_hit_ratio']} "
                f"unique={row['unique_form_hit_ratio']:.3f} "
                f"ambiguous={row['token_ambiguous_ratio']:.3f}"
            )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
