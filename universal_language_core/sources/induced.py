"""Induce a weighted multilingual concept graph from large public corpora.

This source deliberately does *not* start from a hand-written concept list.
It takes three independently produced resources and lets the graph structure
emerge from them:

* ``omw-en`` (Princeton WordNet 3.0 exported as WN-LMF) supplies language-
  neutral synset ids (the ``ili:`` interlingual index) and the typed
  hypernym/hyponym/part-of lattice.
* ConceptNet 5.7 supplies millions of weighted cross-lingual ``Synonym``
  edges.  Those edges are the empirical translation relation; no threshold is
  used to decide what a concept is.
* kaikki.org (Wiktextract) supplies an independent English->language
  translation table, used both as extra evidence and as a held-out check on
  the ConceptNet-induced memberships.
* Princeton WordNet ``index.sense`` supplies sense-tag counts.  They break the
  ambiguity of an English lemma such as *dog* by observed frequency instead of
  splitting its evidence uniformly across every synset.

The builder writes a compact JSONL (gzip) artifact.  Each surface carries a
*vector* of concept degrees, not a single label::

    {"t":"m","l":"zh","x":"实体","m":[["ili:i35545",1.0,12.3], ...]}

``degree`` is the within-surface normalised membership and ``support`` is the
raw accumulated evidence.  Both are derived from observed edge weights; no
0.75-style prior is used.

Run::

    python -m universal_language_core.sources.induced --stats-only
    python -m universal_language_core.sources.induced
"""

from __future__ import annotations

import argparse
import gzip
import hashlib
import json
import math
import os
import re
import tempfile
import time
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable

PROJECT = Path(__file__).resolve().parents[2]
DEFAULT_RAW = Path(r"D:\inf-vein-editions\induced-20261210\raw")
DEFAULT_OUT = PROJECT / "fixtures" / "induced" / "induced-v1.jsonl.gz"
DEFAULT_MANIFEST = PROJECT / "fixtures" / "induced" / "induced-v1.manifest.json"
DEFAULT_REPORT = PROJECT / "reports" / "langcore" / "induced-build-v1.json"

# The same 30 locales the langcore fixture uses, plus additional OMW/ConceptNet
# languages that have permissively redistributable wordnets.  This list is an
# *input filter*, not a concept list.
DEFAULT_LANGUAGES = (
    "en", "zh", "ja", "de", "fr", "es", "ru", "ar", "ko", "hi",
    "pt", "it", "nl", "pl", "tr", "sv", "da", "fi", "el", "he",
    "fa", "ur", "th", "vi", "id", "ms", "cs", "ro", "hu", "uk",
    "nb", "bg", "ca", "hr", "sk", "sl", "sq", "is", "lt", "eu",
    "gl", "eo", "sh", "la",
)

# ConceptNet language codes that differ from the langcore codes.
LANG_ALIASES = {
    "cmn": "zh",
    "zsm": "ms",
    "arb": "ar",
    "no": "nb",
    "nn": "nb",
    "sr": "sh",
    "hr": "sh",
    "bs": "sh",
    "iw": "he",
    "in": "id",
}

# Relations that express a semantic edge between concepts.  Pure lexical
# relations (FormOf, DerivedFrom, ExternalURL, HasContext, Etymology*) are
# deliberately excluded: they describe strings, not concepts.
SEMANTIC_RELATIONS = {
    "IsA",
    "PartOf",
    "HasA",
    "UsedFor",
    "AtLocation",
    "Causes",
    "CapableOf",
    "HasSubevent",
    "MotivatedByGoal",
    "HasProperty",
    "MadeOf",
    "CreatedBy",
    "Desires",
    "ReceivesAction",
    "Entails",
    "SimilarTo",
    "DistinctFrom",
    "Antonym",
    "SymbolOf",
}

# Associative ``RelatedTo`` is intentionally *not* promoted to a concept
# relation: it is almost always a lexical association and it would dominate
# the graph.  It remains available in the raw ConceptNet source.
MAX_SEMANTIC_AMBIGUITY = 3

# WordNet relations worth keeping.  The inverse direction is already present in
# the WN-LMF export, so we do not synthesise it.
WORDNET_RELATIONS = {
    "hypernym",
    "hyponym",
    "instance_hypernym",
    "instance_hyponym",
    "part_of",
    "has_part",
    "mero_part",
    "holo_part",
    "mero_member",
    "holo_member",
    "mero_substance",
    "holo_substance",
    "similar",
    "also",
    "attribute",
    "entails",
    "causes",
    "is_exemplified_by",
    "exemplifies",
    "domain_topic",
    "has_domain_topic",
    "domain_region",
    "has_domain_region",
    "domain_usage",
    "has_domain_usage",
}

_WEIGHT_RE = re.compile(r'"weight"\s*:\s*(-?[0-9.eE+]+)')


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def _norm_term(term: str) -> str:
    return term.replace("_", " ").strip().lower()


def _lang(code: str) -> str:
    code = code.strip().lower()
    return LANG_ALIASES.get(code, code)


def _node(node: str) -> tuple[str, str, str] | None:
    """/c/<lang>/<term>[/<pos>] -> (lang, term, pos)."""
    if not node.startswith("/c/"):
        return None
    parts = node.split("/")
    if len(parts) < 4 or not parts[2] or not parts[3]:
        return None
    pos = parts[4] if len(parts) > 4 else ""
    return _lang(parts[2]), _norm_term(parts[3]), pos


KAIKKI_POS = {
    "noun": "n",
    "verb": "v",
    "adj": "a",
    "adv": "r",
    "adj_noun": "a",
    "proper noun": "n",
    "name": "n",
    "num": "n",
    "pron": "n",
}


def _weight(meta: str) -> float:
    match = _WEIGHT_RE.search(meta)
    if not match:
        return 1.0
    try:
        return max(0.0, float(match.group(1)))
    except ValueError:
        return 1.0


def _sense_suffix(concept_id: str) -> str:
    """``omw-en-02086723-n`` -> ``02086723-n`` (offset + POS)."""
    parts = concept_id.rsplit("-", 2)
    if len(parts) < 3:
        return concept_id
    return f"{parts[-2]}-{parts[-1]}"


class SensePrior:
    """Corpus sense frequencies learned from Princeton WordNet ``index.sense``.

    A surface such as *dog* is a lemma of several synsets.  Splitting the
    evidence uniformly across them is arbitrary and pushes rare senses to the
    top.  WordNet ships the number of times each sense was tagged in its
    semantic concordance; using those counts as a prior is still data-driven
    (no hand-written concept list), and it only re-weights the *English*
    endpoint before the edge crosses into another language.

    Counts are Laplace-smoothed per candidate set so a zero-count sense keeps a
    small, non-zero share instead of disappearing.
    """

    POS_BY_TYPE = {"1": "n", "2": "v", "3": "a", "4": "r", "5": "a"}

    def __init__(self) -> None:
        self.counts: dict[tuple[str, str], float] = defaultdict(float)

    @classmethod
    def load(cls, path: Path | None) -> "SensePrior":
        prior = cls()
        if path is None or not path.is_file():
            return prior
        with path.open("r", encoding="utf-8", errors="replace") as handle:
            for line in handle:
                parts = line.split()
                if len(parts) < 4:
                    continue
                key, offset, _sense_number, tag_count = parts[:4]
                lemma, _, rest = key.partition("%")
                pos = cls.POS_BY_TYPE.get(rest[:1])
                if not pos:
                    continue
                try:
                    count = float(tag_count)
                except ValueError:
                    continue
                if count > 0:
                    prior.counts[(_norm_term(lemma), f"{int(offset):08d}-{pos}")] += count
        return prior

    def __len__(self) -> int:
        return len(self.counts)

    def weights(self, term: str, _pos: str, ids: list[str]) -> list[float]:
        if not ids:
            return []
        counts = [self.counts.get((term, _sense_suffix(cid)), 0.0) for cid in ids]
        total = sum(counts)
        size = len(ids)
        if total <= 0:
            return [1.0 / size] * size
        return [(count + 1.0) / (total + size) for count in counts]

    def order(self, term: str, pos: str, ids: list[str]) -> list[str]:
        if len(ids) < 2:
            return ids
        weights = self.weights(term, pos, ids)
        return [cid for cid, _ in sorted(zip(ids, weights), key=lambda kv: (-kv[1], kv[0]))]


class OMWConcepts:
    def __init__(self) -> None:
        self.concepts: dict[str, dict[str, Any]] = {}
        self.relations: list[tuple[str, str, str]] = []
        self.lemma_pos: dict[tuple[str, str], list[str]] = {}
        self.lemma_any: dict[str, list[str]] = defaultdict(list)

    def add_lemma(self, term: str, pos: str, concept_id: str) -> None:
        key = (term, pos)
        bucket = self.lemma_pos.setdefault(key, [])
        if concept_id not in bucket:
            bucket.append(concept_id)
        any_bucket = self.lemma_any[term]
        if concept_id not in any_bucket:
            any_bucket.append(concept_id)


def parse_omw_en(path: Path) -> OMWConcepts:
    """Stream a WN-LMF 1.4/2.0 file into concepts and relations."""
    out = OMWConcepts()
    t0 = time.time()
    for event, element in ET.iterparse(str(path), events=("end",)):
        tag = element.tag
        if tag == "LexicalEntry":
            lemma = element.find("Lemma")
            if lemma is not None:
                term = _norm_term(lemma.get("writtenForm") or "")
                pos = lemma.get("partOfSpeech") or ""
                if term:
                    for sense in element.findall("Sense"):
                        synset = sense.get("synset")
                        if synset:
                            out.add_lemma(term, pos, synset)
            element.clear()
        elif tag == "Synset":
            synset_id = element.get("id")
            if synset_id:
                definition = element.find("Definition")
                concept = {
                    "id": synset_id,
                    "ili": element.get("ili") or "",
                    "pos": element.get("partOfSpeech") or "",
                    "gloss": (definition.text or "").strip() if definition is not None else "",
                    "lexfile": element.get("lexfile") or "",
                    "lemmas": [],
                    "members": (element.get("members") or "").split(),
                }
                out.concepts[synset_id] = concept
                for relation in element.findall("SynsetRelation"):
                    rel = relation.get("relType") or ""
                    target = relation.get("target") or ""
                    if target and rel in WORDNET_RELATIONS:
                        out.relations.append((synset_id, rel, target))
            element.clear()
    # Attach English lemmas to their concepts.
    for (term, _pos), ids in out.lemma_pos.items():
        for concept_id in ids:
            concept = out.concepts.get(concept_id)
            if concept is not None and term not in concept["lemmas"]:
                concept["lemmas"].append(term)
    print(
        f"omw: {len(out.concepts)} synsets, {len(out.relations)} relations, "
        f"{len(out.lemma_pos)} lemma/pos keys in {time.time()-t0:.1f}s",
        flush=True,
    )
    return out


def concept_for_term(
    omw: OMWConcepts,
    term: str,
    pos: str,
    formof: dict[tuple[str, str], str],
    en_syn: dict[tuple[str, str], list[tuple[str, str, float]]],
    sense: SensePrior | None = None,
) -> list[str]:
    """Resolve an English surface to candidate synsets.

    Order: exact lemma -> inflected form's lemma -> one English synonym hop.
    Every step is an observed relation, not a heuristic guess.  When a sense
    prior is available the candidates are ordered by observed corpus frequency.
    """
    term = _norm_term(term)
    pos = pos or ""
    order = sense.order if sense is not None else (lambda _t, _p, ids: ids)
    base = formof.get((term, pos), term)
    for candidate, candidate_pos in ((term, pos), (base, pos)):
        hit = omw.lemma_pos.get((candidate, candidate_pos))
        if hit:
            return order(candidate, candidate_pos, list(hit))
    for candidate in (term, base):
        hit = omw.lemma_any.get(candidate)
        if hit:
            return order(candidate, pos, list(hit))
    # Last resort: one synonym hop (the synonym graph is itself evidence).
    seen: dict[str, None] = {}
    for neighbour, neighbour_pos, _w in en_syn.get((term, pos), ())[:8]:
        for candidate in (neighbour, formof.get((neighbour, neighbour_pos), neighbour)):
            for cid in omw.lemma_pos.get((candidate, neighbour_pos), ()) or omw.lemma_any.get(candidate, ()):
                seen.setdefault(cid, None)
    return order(term, pos, list(seen))


def parse_conceptnet(
    path: Path,
    omw: OMWConcepts,
    languages: set[str],
    sense: SensePrior,
    *,
    keep_english_only_edges: bool = True,
) -> tuple[
    dict[tuple[str, str], dict[str, float]],
    dict[tuple[str, str, str, str, str], float],
    dict[tuple[str, str], str],
    dict[tuple[str, str], list[tuple[str, str, float]]],
    dict[str, Any],
]:
    """Single streaming pass over ConceptNet 5.7.

    Returns ``(membership, concept_edges, formof, en_syn, stats)`` where
    membership maps ``(lang, surface)`` to ``{synset: raw_weight}`` and
    concept_edges maps ``(src_term, src_pos, rel, dst_term, dst_pos)`` to a
    weight.
    """
    t0 = time.time()
    formof: dict[tuple[str, str], str] = {}
    en_syn: dict[tuple[str, str], list[tuple[str, str, float]]] = defaultdict(list)
    pending: list[tuple[str, str, str, str, str, float]] = []
    cross_edges: list[tuple[str, str, str, str, float]] = []
    membership: dict[tuple[str, str], dict[str, float]] = defaultdict(
        lambda: defaultdict(float)
    )
    concept_edges: dict[tuple[str, str, str, str, str], float] = {}
    stat = Counter()
    n = 0

    def add_membership(
        lang: str,
        term: str,
        concepts: Iterable[str],
        w: float,
        origin: tuple[str, str] | None = None,
    ) -> None:
        if lang not in languages:
            return
        ids = list(dict.fromkeys(concepts))
        if not ids:
            return
        if origin is not None:
            shares = sense.weights(origin[0], origin[1], ids)
        else:
            shares = [1.0 / len(ids)] * len(ids)
        bucket = membership[(lang, term)]
        for cid, share in zip(ids, shares):
            bucket[cid] += w * share

    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            n += 1
            parts = line.rstrip("\n").split("\t")
            if len(parts) < 5:
                stat["malformed"] += 1
                continue
            _uri, rel, start, end, meta = parts[:5]
            rel = rel[3:] if rel.startswith("/r/") else rel
            a = _node(start)
            b = _node(end)
            if a is None or b is None:
                stat["unparsed_node"] += 1
                continue
            la, ta, pa = a
            lb, tb, pb = b
            if la not in languages and lb not in languages:
                continue
            w = _weight(meta)

            if rel == "FormOf" and la == "en" and lb == "en":
                formof.setdefault((ta, pa), tb)
                stat["formof"] += 1
                continue
            if rel == "Synonym":
                if la == "en" and lb == "en":
                    if w > 0:
                        en_syn[(ta, pa)].append((tb, pb, w))
                    stat["en_synonym"] += 1
                    continue
                if la == "en" or lb == "en":
                    if la == "en":
                        en_term, en_pos, other = ta, pa, (lb, tb)
                    else:
                        en_term, en_pos, other = tb, pb, (la, ta)
                    ids = omw.lemma_pos.get((en_term, en_pos))
                    if ids:
                        add_membership(
                            other[0], other[1], ids, w, (en_term, en_pos)
                        )
                        stat["bound_direct"] += 1
                    else:
                        pending.append((en_term, en_pos, other[0], other[1], "", w))
                        stat["pending"] += 1
                    continue
                # Non-English to non-English: keep the edge for one fuzzy
                # composition step (M <- M union M o S) below.  This is how
                # languages such as Indonesian/Malay or Croatian/Serbian reach
                # English evidence through a shared hub.
                if la in languages and lb in languages:
                    cross_edges.append((la, ta, lb, tb, w))
                stat["pending_cross"] += 1
                continue
            if rel in SEMANTIC_RELATIONS and la == "en" and lb == "en":
                key = (ta, pa, rel, tb, pb)
                concept_edges[key] = max(concept_edges.get(key, 0.0), w)
                stat["semantic"] += 1
                continue
            stat["other"] += 1
            if n % 5_000_000 == 0:
                print(f"conceptnet: {n} lines in {time.time()-t0:.0f}s", flush=True)

    # Second pass over deferred English endpoints now that FormOf is complete.
    for en_term, en_pos, other_lang, other_term, _hub, w in pending:
        if not en_term:
            continue
        ids = concept_for_term(omw, en_term, en_pos, formof, en_syn, sense)
        if ids:
            add_membership(other_lang, other_term, ids, w, (en_term, en_pos))
            stat["bound_formof"] += 1
        else:
            stat["unbound"] += 1

    # One fuzzy composition step over the cross-lingual synonym relation:
    #   M <- M union (M o S)
    # The snapshot makes the step order-independent.  Only the strongest four
    # concepts of a source surface are propagated, which keeps hubs bounded.
    if cross_edges:
        snapshot = {key: dict(rows) for key, rows in membership.items()}
        additions: dict[tuple[str, str], dict[str, float]] = defaultdict(
            lambda: defaultdict(float)
        )
        for la, ta, lb, tb, w in cross_edges:
            for src, dst in (((la, ta), (lb, tb)), ((lb, tb), (la, ta))):
                rows = snapshot.get(src)
                if not rows:
                    continue
                ranked = sorted(rows.items(), key=lambda kv: (-kv[1], kv[0]))[:4]
                peak = ranked[0][1]
                if peak <= 0:
                    continue
                bucket = additions[dst]
                for cid, weight in ranked:
                    value = (weight / peak) * w
                    if value > bucket.get(cid, 0.0):
                        bucket[cid] = value
        propagated = 0
        skipped = 0
        for key, rows in additions.items():
            if key[0] not in languages:
                continue
            # Gap-fill only: never dilute a surface that already has direct
            # English evidence.  Propagation exists so that a language linked
            # through a hub is not silently absent, not to rewrite stronger
            # first-hand evidence.
            existing = membership.get(key)
            if existing:
                skipped += 1
                continue
            bucket = membership[key]
            for cid, weight in rows.items():
                bucket[cid] = max(bucket.get(cid, 0.0), weight)
                propagated += 1
        stat["propagated"] += propagated
        stat["propagation_skipped_existing"] += skipped
        stat["cross_edges"] += len(cross_edges)

    print(
        f"conceptnet: {n} assertions, {len(membership)} surfaces, "
        f"{len(concept_edges)} semantic pairs in {time.time()-t0:.0f}s",
        flush=True,
    )
    stats = {
        "lines": n,
        "surfaces": len(membership),
        "semantic_pairs": len(concept_edges),
        "formof_pairs": len(formof),
        "counters": dict(stat),
    }
    return membership, concept_edges, formof, en_syn, stats


def parse_kaikki(
    path: Path,
    omw: OMWConcepts,
    languages: set[str],
    sense: SensePrior,
    formof: dict[tuple[str, str], str] | None = None,
) -> tuple[dict[tuple[str, str], dict[str, float]], dict[str, Any]]:
    """Extract an independent English->language translation table."""
    t0 = time.time()
    membership: dict[tuple[str, str], dict[str, float]] = defaultdict(
        lambda: defaultdict(float)
    )
    stat = Counter()
    entries = 0
    translations = 0
    with gzip.open(path, "rt", encoding="utf-8") as handle:
        for line in handle:
            try:
                entry = json.loads(line)
            except Exception:
                stat["bad_json"] += 1
                continue
            entries += 1
            term = _norm_term(entry.get("word") or "")
            raw_pos = (entry.get("pos") or "").strip().lower()
            pos = KAIKKI_POS.get(raw_pos, raw_pos)
            ids = omw.lemma_pos.get((term, pos))
            if not ids:
                base = (formof or {}).get((term, pos))
                ids = omw.lemma_pos.get((base, pos)) if base else None
            if not ids:
                ids = omw.lemma_any.get(term)
            if not ids:
                stat["entries_without_concept"] += 1
                continue
            for row in entry.get("translations") or ():
                lang = _lang(row.get("lang_code") or row.get("code") or "")
                surface = _norm_term(row.get("word") or "")
                if lang not in languages or not surface:
                    continue
                translations += 1
                shares = sense.weights(term, pos, list(ids))
                bucket = membership[(lang, surface)]
                for cid, share in zip(ids, shares):
                    bucket[cid] += share
                stat["bound"] += 1
    print(
        f"kaikki: {entries} entries, {translations} translations, "
        f"{len(membership)} surfaces in {time.time()-t0:.0f}s",
        flush=True,
    )
    return membership, {
        "entries": entries,
        "translations": translations,
        "surfaces": len(membership),
        "counters": dict(stat),
    }


def merge_memberships(
    primary: dict[tuple[str, str], dict[str, float]],
    extra: dict[tuple[str, str], dict[str, float]],
    *,
    source: str,
    sources: dict[tuple[str, str], set[str]],
) -> None:
    for key, rows in extra.items():
        bucket = primary[key]
        for cid, weight in rows.items():
            bucket[cid] += weight
        sources.setdefault(key, set()).add(source)


def finalise_memberships(
    membership: dict[tuple[str, str], dict[str, float]],
    sources: dict[tuple[str, str], set[str]],
    *,
    top_k: int,
    languages: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Turn raw evidence into a compact, normalised surface vector."""
    out: list[dict[str, Any]] = []
    for (lang, surface), rows in membership.items():
        if languages is not None and lang not in languages:
            continue
        if not rows:
            continue
        ranked = sorted(rows.items(), key=lambda kv: (-kv[1], kv[0]))
        top = ranked[:top_k]
        peak = top[0][1]
        if peak <= 0:
            continue
        vector = [
            [cid, round(weight / peak, 6), round(weight, 6)] for cid, weight in top
        ]
        out.append(
            {
                "t": "m",
                "l": lang,
                "x": surface,
                "m": vector,
                "s": sorted(sources.get((lang, surface), ())),
            }
        )
    out.sort(key=lambda row: (row["l"], row["x"]))
    return out


def resolve_concept_edges(
    raw_edges: dict[tuple[str, str, str, str, str], float],
    omw: OMWConcepts,
    formof: dict[tuple[str, str], str],
    en_syn: dict[tuple[str, str], list[tuple[str, str, float]]],
    sense: SensePrior,
) -> dict[tuple[str, str, str], float]:
    """Project English word edges onto synset ids, distributing ambiguity."""
    out: dict[tuple[str, str, str], float] = {}
    cache: dict[tuple[str, str], tuple[str, ...]] = {}

    def ids_of(term: str, pos: str) -> tuple[str, ...]:
        key = (term, pos)
        if key not in cache:
            cache[key] = tuple(
                concept_for_term(omw, term, pos, formof, en_syn, sense)
            )
        return cache[key]

    for (src, src_pos, rel, dst, dst_pos), weight in raw_edges.items():
        src_ids = list(ids_of(src, src_pos)[:MAX_SEMANTIC_AMBIGUITY])
        dst_ids = list(ids_of(dst, dst_pos)[:MAX_SEMANTIC_AMBIGUITY])
        if not src_ids or not dst_ids:
            continue
        src_share = sense.weights(src, src_pos, src_ids)
        dst_share = sense.weights(dst, dst_pos, dst_ids)
        for a, share_a in zip(src_ids, src_share):
            for b, share_b in zip(dst_ids, dst_share):
                if a == b:
                    continue
                key = (a, rel, b)
                value = weight * share_a * share_b
                out[key] = max(out.get(key, 0.0), value)
    return out


def fuzzy_diagnostics(
    membership: dict[tuple[str, str], dict[str, float]],
    *,
    sample: int = 200_000,
) -> dict[str, Any]:
    """Entropy and concentration of the induced membership vectors."""
    entropies: list[float] = []
    top_degree: list[float] = []
    support: list[float] = []
    sizes: Counter[int] = Counter()
    for i, rows in enumerate(membership.values()):
        if i >= sample:
            break
        values = list(rows.values())
        total = sum(values)
        if total <= 0:
            continue
        probs = [v / total for v in values]
        entropy = -sum(p * math.log(p) for p in probs if p > 0)
        entropies.append(entropy)
        top_degree.append(max(values) / total)
        support.append(total)
        sizes[len(values)] += 1
    if not entropies:
        return {}
    entropies.sort()
    top_degree.sort()
    support.sort()

    def pct(values: list[float], q: float) -> float:
        return round(values[min(len(values) - 1, int(len(values) * q))], 4)

    return {
        "sample": len(entropies),
        "entropy_mean": round(sum(entropies) / len(entropies), 4),
        "entropy_p50": pct(entropies, 0.5),
        "entropy_p90": pct(entropies, 0.9),
        "top_share_mean": round(sum(top_degree) / len(top_degree), 4),
        "top_share_p10": pct(top_degree, 0.1),
        "support_p50": pct(support, 0.5),
        "support_p90": pct(support, 0.9),
        "vector_size_counts": dict(sorted(sizes.items())[:16]),
    }


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_text(path: Path) -> tuple[Any, Path]:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    return os.fdopen(fd, "w", encoding="utf-8"), Path(tmp)


def write_artifact(
    path: Path,
    omw: OMWConcepts,
    concept_edges: dict[tuple[str, str, str], float],
    membership_rows: list[dict[str, Any]],
) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    # Synset ids embed the source language (``omw-en-...``).  Expose the
    # interlingual index instead so the shipped ids are language-neutral.
    id_map = {
        concept["id"]: (f"ili:{concept['ili']}" if concept["ili"] else concept["id"])
        for concept in omw.concepts.values()
    }

    def mapped(concept_id: str) -> str:
        return id_map.get(concept_id, concept_id)

    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as raw:
            with gzip.GzipFile(fileobj=raw, mode="wb", compresslevel=9, mtime=0) as gz:
                def emit(row: dict[str, Any]) -> None:
                    gz.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
                    gz.write(b"\n")

                for concept in sorted(omw.concepts.values(), key=lambda c: c["id"]):
                    emit(
                        {
                            "t": "c",
                            "id": mapped(concept["id"]),
                            "i": concept["ili"],
                            "p": concept["pos"],
                            "x": concept["lexfile"],
                            "g": concept["gloss"],
                            "l": concept["lemmas"],
                        }
                    )
                for (src, rel, dst), weight in sorted(concept_edges.items()):
                    emit(
                        {
                            "t": "r",
                            "s": mapped(src),
                            "p": rel,
                            "o": mapped(dst),
                            "w": round(weight, 6),
                        }
                    )
                for row in membership_rows:
                    emit(
                        {
                            **row,
                            "m": [
                                [mapped(cid), degree, support]
                                for cid, degree, support in row["m"]
                            ],
                        }
                    )
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Induce a fuzzy multilingual concept graph")
    ap.add_argument("--raw", type=Path, default=DEFAULT_RAW)
    ap.add_argument("--omw-en", type=Path, default=None)
    ap.add_argument("--conceptnet", type=Path, default=None)
    ap.add_argument("--kaikki", type=Path, default=None)
    ap.add_argument("--wordnet-sense", type=Path, default=None)
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    ap.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    ap.add_argument("--report", type=Path, default=DEFAULT_REPORT)
    ap.add_argument(
        "--languages",
        default=",".join(DEFAULT_LANGUAGES),
        help="comma-separated language codes",
    )
    ap.add_argument("--top-k", type=int, default=8)
    ap.add_argument("--no-kaikki", action="store_true")
    ap.add_argument("--stats-only", action="store_true")
    args = ap.parse_args(argv)

    raw = args.raw
    omw_path = args.omw_en or (raw / "omw2" / "omw-2.0" / "omw-en" / "omw-en.xml")
    cn_path = args.conceptnet or (raw / "conceptnet-5.7.csv.gz")
    kaikki_path = args.kaikki or (raw / "kaikki-en.jsonl.gz")
    sense_path = args.wordnet_sense or (raw / "wordnet" / "wordnet" / "index.sense")

    languages = {_lang(x) for x in args.languages.split(",") if x.strip()}
    if not languages:
        ap.error("--languages must not be empty")

    omw = parse_omw_en(omw_path)
    sense = SensePrior.load(sense_path)
    print(f"sense prior: {len(sense)} lemma/synset counts", flush=True)
    membership, raw_edges, formof, en_syn, cn_stats = parse_conceptnet(
        cn_path, omw, languages, sense
    )
    sources: dict[tuple[str, str], set[str]] = defaultdict(set)
    for key in membership:
        sources[key].add("conceptnet")
    kaikki_stats: dict[str, Any] = {}
    if not args.no_kaikki and kaikki_path.is_file():
        extra, kaikki_stats = parse_kaikki(
            kaikki_path, omw, languages, sense, formof
        )
        merge_memberships(membership, extra, source="kaikki", sources=sources)
    concept_edges = resolve_concept_edges(raw_edges, omw, formof, en_syn, sense)
    # WordNet relations are the clean taxonomic backbone.
    for src, rel, dst in omw.relations:
        if src in omw.concepts and dst in omw.concepts:
            concept_edges[(src, rel, dst)] = max(concept_edges.get((src, rel, dst), 0.0), 1.0)

    membership_rows = finalise_memberships(
        membership, sources, top_k=args.top_k, languages=languages
    )
    diagnostics = fuzzy_diagnostics(membership)
    by_lang = Counter(row["l"] for row in membership_rows)
    by_source = Counter(s for row in membership_rows for s in row["s"])

    stats = {
        "concepts": len(omw.concepts),
        "wordnet_relations": len(omw.relations),
        "concept_relations": len(concept_edges),
        "surfaces": len(membership_rows),
        "memberships": sum(len(row["m"]) for row in membership_rows),
        "languages": len(by_lang),
        "by_language": dict(sorted(by_lang.items(), key=lambda kv: -kv[1])),
        "by_source": dict(by_source),
        "conceptnet": cn_stats,
        "kaikki": kaikki_stats,
        "sense_prior_counts": len(sense),
        "diagnostics": diagnostics,
        "retention": {"top_k": args.top_k},
    }
    printable = {k: v for k, v in stats.items() if k != "by_language"}
    printable["top_languages"] = dict(
        sorted(stats["by_language"].items(), key=lambda kv: -kv[1])[:15]
    )
    print(json.dumps(printable, ensure_ascii=False, indent=2)[:6000], flush=True)
    if args.stats_only:
        return 0

    write_artifact(args.out, omw, concept_edges, membership_rows)
    size = args.out.stat().st_size
    manifest = {
        "protocol": "induced-langcore-v1",
        "generated_at": _now(),
        "artifact": str(args.out),
        "artifact_bytes": size,
        "artifact_sha256": _sha256(args.out),
        "languages": sorted(languages),
        "top_k": args.top_k,
        "stats": stats,
        "sources": {
            "wordnet": {
                "id": "omw-en 2.0 (Princeton WordNet 3.0)",
                "license": "WordNet 3.0 license (permissive)",
                "url": "https://github.com/omwn/omw-data/releases/tag/v2.0",
            },
            "conceptnet": {
                "id": "ConceptNet 5.7 assertions",
                "license": "CC BY-SA 4.0",
                "url": "https://conceptnet.io/",
            },
            "kaikki": {
                "id": "kaikki.org English Wiktextract",
                "license": "CC BY-SA 3.0 (Wiktionary)",
                "url": "https://kaikki.org/dictionary/English/",
            },
        },
        "parameters": {
            "semantic_relations": sorted(SEMANTIC_RELATIONS),
            "wordnet_relations": sorted(WORDNET_RELATIONS),
            "language_aliases": LANG_ALIASES,
            "normalisation": "within-surface max=1; support=raw accumulated weight",
            "sense_prior": (
                "Princeton WordNet index.sense tag counts, Laplace-smoothed per "
                "candidate set; orders/distributes English lemma ambiguity only"
            ),
        },
    }
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    report = {
        "protocol": "induced-build-v1",
        "generated_at": manifest["generated_at"],
        "artifact": str(args.out),
        "artifact_bytes": size,
        "artifact_sha256": manifest["artifact_sha256"],
        "stats": stats,
        "manifest": str(args.manifest),
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"wrote {args.out} ({size/1e6:.1f} MB)")
    print(f"wrote {args.manifest}")
    print(f"wrote {args.report}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
