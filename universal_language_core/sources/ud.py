#!/usr/bin/env python3
"""Universal Dependencies surface audit.

UD is *not* parallel across languages, so it does not create concepts.  It is
used for one honest job: measure whether the language core can address real
surface forms losslessly, per script, on real annotated text.

Run::

    python -m universal_language_core.sources.ud
    python -m universal_language_core.sources.ud --offline --languages en,hi,zh
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..identity import is_lossless, surface_units
from . import fetch_text


def dependency_sentences(text):
    """Read annotated material without deriving dependencies from word order.

    Multiword surface rows and empty nodes do not replace syntactic words.
    Basic head references are checked sentence-locally by the extractor.
    """
    for number,block in enumerate(text.strip().split('\n\n'),1):
        rows=[];identity=str(number)
        for line in block.splitlines():
            if line.startswith('# sent_id = '):identity=line.split(' = ',1)[1]
            if not line or line.startswith('#'):continue
            fields=line.split('\t')
            if len(fields)!=10:raise ValueError('invalid_conllu_columns')
            if '-' in fields[0] or '.' in fields[0]:continue
            features={}
            if fields[5]!='_':
                for item in fields[5].split('|'):
                    key,value=item.split('=',1)
                    if key in features:raise ValueError('duplicate_morphological_feature')
                    features[key]=value
            rows.append({'id':int(fields[0]),'form':fields[1],'lemma':fields[2],
                'upos':fields[3],'features':features,'head':int(fields[6]),'relation':fields[7]})
        if rows:yield identity,rows


def extract_grammar(manifest):
    """Distill training-only candidate profiles, retaining source witnesses.

    No development/test annotations enter the resulting grammar. Profiles are
    typed annotation identities, not learned source-world facts or a parser.
    """
    import hashlib
    from collections import defaultdict
    from ..identity import normalize_surface
    def digest(value):
        return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    profiles={};words=defaultdict(dict);sources=[];statistics={}
    for source in manifest:
        if source.get('split')!='train' or not source.get('included_in_kernel',True):continue
        raw=Path(source['path']).read_bytes()
        if hashlib.sha256(raw).hexdigest()!=source['sha256']:raise ValueError('changed_training_material')
        language=source['language'];sid='ud:'+source['sha256']
        sources.append({k:source[k] for k in ('language','treebank','release','url','sha256')}|{'id':sid,'split':'train'})
        count=sentences=0
        for sentence,rows in dependency_sentences(raw.decode('utf-8').replace('\r\n','\n')):
            indexed={row['id']:row for row in rows}
            if len(indexed)!=len(rows) or set(indexed)!=set(range(1,len(rows)+1)):
                raise ValueError('ambiguous_dependency_words')
            if sum(row['head']==0 for row in rows)!=1:raise ValueError('invalid_dependency_root')
            for row in rows:
                visited=set();cursor=row['id']
                while cursor:
                    if cursor in visited or cursor not in indexed:raise ValueError('cyclic_or_foreign_dependency')
                    visited.add(cursor);cursor=indexed[cursor]['head']
                if (row['head']==0)!=(row['relation']=='root'):raise ValueError('unbound_dependency_root')
                profile={'upos':row['upos'],'features':row['features'],'relation':row['relation'],
                    'head_upos':indexed[row['head']]['upos'] if row['head'] else 'ROOT'}
                pid='ud-profile:'+digest(profile);profiles[pid]=profile
                surface=normalize_surface(row['form'])
                if not surface:continue
                key=(language,surface)
                entry=words[key].setdefault((pid,sid),{'id':pid,'source':sid,'count':0,
                    'witness':{'sentence':sentence,'token':row['id'],'head':row['head']}})
                entry['count']+=1;count+=1
            sentences+=1
        statistics[language]={'sentences':sentences,'tokens':count}
    body={'protocol':'ud-grammar-candidates-v1','sources':sorted(sources,key=lambda r:r['id']),
        'profiles':dict(sorted(profiles.items())),
        'witnesses':[{'language':lang,'surface':surface,'profiles':[entries[k] for k in sorted(entries)]}
                     for (lang,surface),entries in sorted(words.items())],
        'statistics':statistics,'authority':'grammar_candidates_only_not_parse_or_fact_permission'}
    return {**body,'id':digest(body)}

PROJECT = Path(__file__).resolve().parents[2]
DEFAULT_CACHE = PROJECT / ".cache" / "ud"
DEFAULT_OUT = PROJECT / "reports" / "langcore" / "surface-audit-v1.json"

UD_REPOS = {
    "en": ("English-EWT", "en_ewt"),
    "zh": ("Chinese-GSD", "zh_gsd"),
    "ja": ("Japanese-GSD", "ja_gsd"),
    "de": ("German-GSD", "de_gsd"),
    "fr": ("French-GSD", "fr_gsd"),
    "es": ("Spanish-GSD", "es_gsd"),
    "ru": ("Russian-GSD", "ru_gsd"),
    "ar": ("Arabic-PADT", "ar_padt"),
    "ko": ("Korean-GSD", "ko_gsd"),
    "hi": ("Hindi-HDTB", "hi_hdtb"),
    "pt": ("Portuguese-GSD", "pt_gsd"),
    "it": ("Italian-ISDT", "it_isdt"),
    "nl": ("Dutch-Alpino", "nl_alpino"),
    "pl": ("Polish-PDB", "pl_pdb"),
    "tr": ("Turkish-IMST", "tr_imst"),
}

_ASCII_EXACT = re.compile(r"[A-Za-z0-9]+\Z")
_ASCII_ANY = re.compile(r"[A-Za-z0-9]")
_COMBINING = frozenset({"Mn", "Mc", "Me"})


def _script(ch: str) -> str:
    code = ord(ch)
    if 0x0041 <= code <= 0x024F:
        return "latin"
    if 0x0400 <= code <= 0x04FF:
        return "cyrillic"
    if 0x0600 <= code <= 0x06FF:
        return "arabic"
    if 0x0900 <= code <= 0x097F:
        return "devanagari"
    if 0x3040 <= code <= 0x30FF:
        return "kana"
    if 0x4E00 <= code <= 0x9FFF or 0x3400 <= code <= 0x4DBF:
        return "han"
    if 0xAC00 <= code <= 0xD7AF:
        return "hangul"
    return "other"


def parse_conllu(text: str) -> list[tuple[str, str]]:
    rows: list[tuple[str, str]] = []
    for line in text.splitlines():
        if not line or line.startswith("#"):
            continue
        cols = line.split("\t")
        if len(cols) < 4:
            continue
        tid = cols[0]
        if "-" in tid or "." in tid:
            continue
        form = cols[1]
        upos = cols[3]
        if form and form != "_":
            rows.append((form, upos))
    return rows


def audit_language(
    lang: str,
    *,
    cache_dir: Path,
    offline: bool,
    max_tokens: int | None,
) -> dict[str, Any]:
    repo, prefix = UD_REPOS[lang]
    url = (
        f"https://raw.githubusercontent.com/UniversalDependencies/"
        f"UD_{repo}/master/{prefix}-ud-dev.conllu"
    )
    try:
        text = fetch_text(url, Path(cache_dir) / f"{lang}.conllu", offline=offline)
    except Exception as exc:  # noqa: BLE001
        return {
            "language": lang,
            "status": "blocked",
            "url": url,
            "error": f"{type(exc).__name__}: {exc}",
        }

    rows = parse_conllu(text)
    if max_tokens:
        rows = rows[:max_tokens]
    if not rows:
        return {"language": lang, "status": "empty", "url": url}

    lossless = 0
    ascii_exact = 0
    ascii_partial = 0
    upos: dict[str, int] = {}
    scripts: dict[str, int] = {}
    combining = 0
    lossy_examples: list[dict[str, str]] = []
    naive_examples: list[dict[str, str]] = []

    for form, tag in rows:
        upos[tag] = upos.get(tag, 0) + 1
        if is_lossless(form):
            lossless += 1
        elif len(lossy_examples) < 10:
            lossy_examples.append(
                {"form": form, "units": "".join(surface_units(form))}
            )
        if _ASCII_EXACT.match(form):
            ascii_exact += 1
        if _ASCII_ANY.search(form):
            ascii_partial += 1
        elif len(naive_examples) < 10:
            naive_examples.append({"form": form, "upos": tag})
        for ch in form:
            key = _script(ch)
            scripts[key] = scripts.get(key, 0) + 1
            if unicodedata.category(ch) in _COMBINING:
                combining += 1

    total = len(rows)
    return {
        "language": lang,
        "status": "ok",
        "url": url,
        "tokens": total,
        "unique_forms": len({form for form, _ in rows}),
        "surface_lossless": lossless,
        "surface_lossless_ratio": round(lossless / total, 4),
        "ascii_exact_ratio": round(ascii_exact / total, 4),
        "ascii_partial_ratio": round(ascii_partial / total, 4),
        "combining_marks": combining,
        "scripts": dict(sorted(scripts.items(), key=lambda kv: -kv[1])),
        "upos": dict(sorted(upos.items(), key=lambda kv: -kv[1])),
        "lossy_examples": lossy_examples,
        "no_ascii_examples": naive_examples,
    }


def audit(
    languages: tuple[str, ...],
    *,
    cache_dir: Path,
    offline: bool,
    max_tokens: int | None = None,
) -> dict[str, Any]:
    rows = []
    for lang in languages:
        if lang not in UD_REPOS:
            rows.append({"language": lang, "status": "no-repo"})
            continue
        rows.append(
            audit_language(
                lang, cache_dir=cache_dir, offline=offline, max_tokens=max_tokens
            )
        )
    ok = [r for r in rows if r.get("status") == "ok"]
    return {
        "protocol": "langcore-surface-audit-v1",
        "generated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        "source": "Universal Dependencies dev split",
        "license": "CC BY-SA 4.0 / per-treebank",
        "languages": list(languages),
        "summary": {
            "languages_ok": len(ok),
            "languages_total": len(rows),
            "tokens": sum(r.get("tokens", 0) for r in ok),
            "surface_lossless_ratio": round(
                sum(r["surface_lossless"] for r in ok)
                / max(1, sum(r["tokens"] for r in ok)),
                4,
            ),
            "ascii_exact_ratio": round(
                sum(r.get("ascii_exact_ratio", 0) * r.get("tokens", 0) for r in ok)
                / max(1, sum(r.get("tokens", 0) for r in ok)),
                4,
            ),
            "ascii_partial_ratio": round(
                sum(r.get("ascii_partial_ratio", 0) * r.get("tokens", 0) for r in ok)
                / max(1, sum(r.get("tokens", 0) for r in ok)),
                4,
            ),
        },
        "per_language": rows,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="UD surface audit for the language core")
    ap.add_argument("--languages", default=",".join(UD_REPOS))
    ap.add_argument("--cache", type=Path, default=DEFAULT_CACHE)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--offline", action="store_true")
    ap.add_argument("--max-tokens", type=int, default=0)
    args = ap.parse_args(argv)

    languages = tuple(
        dict.fromkeys(x.strip() for x in args.languages.split(",") if x.strip())
    )
    doc = audit(
        languages,
        cache_dir=args.cache,
        offline=args.offline,
        max_tokens=args.max_tokens or None,
    )
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(f"wrote {args.out}")
    print(json.dumps(doc["summary"], indent=2))
    for row in doc["per_language"]:
        if row.get("status") != "ok":
            print(f"  {row['language']}: {row.get('status')} {row.get('error', '')}")
            continue
        print(
            f"  {row['language']}: tokens={row['tokens']:6d} "
            f"lossless={row['surface_lossless_ratio']:.3f} "
            f"ascii_exact={row['ascii_exact_ratio']:.3f} "
            f"ascii_any={row['ascii_partial_ratio']:.3f}"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
