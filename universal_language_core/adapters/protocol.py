#!/usr/bin/env python3
"""``langcore-v1`` JSON protocol and optional local sidecar.

Two modes::

    echo '{"op":"resolve","lang":"zh","surface":"蓝色"}' | python -m universal_language_core.adapters.protocol
    python -m universal_language_core.adapters.protocol --serve --port 8790

The sidecar is a *read-only* helper.  It has no authority to emit an answer;
it only resolves surfaces to canonical ids, projects ids back to surfaces, and
checks cross-language consistency.  Fate remains the decision authority.
"""

from __future__ import annotations

import argparse
import json
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from ..core import LanguageCore
from ..distinctions import distinction_frame, couple_distinctions, scope_effect

PROTOCOL = "langcore-v1"
PROJECT = Path(__file__).resolve().parents[2]
DEFAULT_FIXTURE = Path(__file__).resolve().parents[1] / 'data' / 'langcore-v1.json'


def _err(op: str, exc: Exception) -> dict[str, Any]:
    return {
        "protocol": PROTOCOL,
        "ok": False,
        "op": op,
        "error": f"{type(exc).__name__}: {exc}",
    }


def _ok(op: str, result: Any) -> dict[str, Any]:
    return {"protocol": PROTOCOL, "ok": True, "op": op, "result": result}


def handle(core: LanguageCore, request: dict[str, Any]) -> dict[str, Any]:
    op = str(request.get("op") or "")
    try:
        if op=='grammar':
            return _ok(op,core.grammar_candidates(request['text'],languages=request.get('languages')))
        if op == 'distinctions':
            frame=distinction_frame(request['text'],request['origin'],request['revision'],
                request.get('nodes',[]),request.get('scopes',[]),complete=request.get('complete',False))
            result={'frame':frame,'coupling':couple_distinctions(frame,request.get('constraints',[]))}
            if request.get('target') is not None:
                result['scope_effect']=scope_effect(frame,request['target']['start'],request['target']['end'])
            return _ok(op,result)
        if op == "health":
            return _ok(
                op,
                {
                    "concepts": len(core.concepts),
                    "witnesses": len(core.table),
                    "languages": list(core.languages),
                },
            )

        if op == "resolve":
            hits = sorted(core.resolve(str(request["lang"]), str(request["surface"])))
            return _ok(
                op,
                {
                    "concept_ids": hits,
                    "unique": hits[0] if len(hits) == 1 else None,
                    "abstained": len(hits) != 1,
                },
            )

        if op == "project":
            cid = str(request["concept_id"])
            langs = request.get("languages") or list(core.languages)
            return _ok(
                op,
                {
                    "concept_id": cid,
                    "label": (core.concept(cid).label if core.concept(cid) else None),
                    "surfaces": {
                        str(lang): list(core.project(cid, str(lang))) for lang in langs
                    },
                },
            )

        if op == "scan":
            return _ok(
                op,
                core.scan(
                    str(request["lang"]),
                    str(request["text"]),
                    allow_single_han=bool(request.get("allow_single_han", False)),
                ).to_dict(),
            )

        if op == "translate":
            cid = core.resolve_one(str(request["lang"]), str(request["surface"]))
            if cid is None:
                return _ok(op, {"concept_id": None, "surface": None})
            to_lang = str(request["to_lang"])
            return _ok(
                op,
                {
                    "concept_id": cid,
                    "surface": core.project_one(cid, to_lang),
                    "surfaces": list(core.project(cid, to_lang)),
                },
            )

        if op == "successor":
            cid = str(request["concept_id"])
            nxt = core.successor(cid)
            return _ok(op, {"concept_id": cid, "successor": nxt})

        if op == "predecessor":
            cid = str(request["concept_id"])
            prev = core.predecessor(cid)
            return _ok(op, {"concept_id": cid, "predecessor": prev})

        if op == "count":
            ids = request.get("ids")
            return _ok(op, {"count": core.count(ids)})

        if op == "set":
            a = set(str(x) for x in request.get("a", []))
            b = set(str(x) for x in request.get("b", []))
            kind = str(request.get("set_op") or "union")
            if kind == "union":
                out = a | b
            elif kind == "intersection":
                out = a & b
            elif kind == "difference":
                out = a - b
            elif kind == "symmetric_difference":
                out = a ^ b
            else:
                raise ValueError(f"unknown set_op: {kind}")
            return _ok(op, {"set_op": kind, "ids": sorted(out), "count": len(out)})

        if op == "verify":
            return _ok(op, core.verify_external(request.get("rows") or []))

        if op == "coverage":
            return _ok(op, core.coverage())

        if op == "agreement":
            return _ok(op, core.audit_agreement())

        if op == "surface":
            lang = request.get("lang")
            return _ok(op, core.surface_lossless(None if lang is None else str(lang)))

        if op == "stats":
            return _ok(op, core.stats())

        raise ValueError(f"unknown op: {op!r}")
    except Exception as exc:  # noqa: BLE001 - protocol boundary
        return _err(op, exc)


class _Handler(BaseHTTPRequestHandler):
    core: LanguageCore
    server_version = "universal-language-core/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:  # keep the sidecar quiet
        return

    def _send(self, status: int, doc: dict[str, Any]) -> None:
        body = json.dumps(doc, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        if self.path in ("/health", "/v1/health"):
            self._send(
                200,
                {
                    "protocol": PROTOCOL,
                    "ok": True,
                    "concepts": len(self.core.concepts),
                    "witnesses": len(self.core.table),
                },
            )
        else:
            self._send(404, {"protocol": PROTOCOL, "ok": False, "error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path not in ("/langcore", "/v1/langcore"):
            self._send(404, {"protocol": PROTOCOL, "ok": False, "error": "not found"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b"{}"
            request = json.loads(raw.decode("utf-8"))
            if not isinstance(request, dict):
                raise ValueError("request must be an object")
        except Exception as exc:  # noqa: BLE001
            self._send(400, _err("", exc))
            return
        self._send(200, handle(self.core, request))


def serve(core: LanguageCore, host: str, port: int) -> None:
    _Handler.core = core
    httpd = ThreadingHTTPServer((host, port), _Handler)
    print(
        f"language core sidecar listening on http://{host}:{port} "
        f"({len(core.concepts)} concepts, {len(core.table)} witnesses)",
        file=sys.stderr,
    )
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        httpd.server_close()


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="langcore-v1 JSON protocol")
    ap.add_argument("--fixture", type=Path, default=DEFAULT_FIXTURE)
    ap.add_argument("--request", type=Path, default=None)
    ap.add_argument("--serve", action="store_true")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8790)
    args = ap.parse_args(argv)

    core = LanguageCore.from_dict(
        json.loads(args.fixture.read_text(encoding="utf-8"))
    )
    if args.serve:
        serve(core, args.host, args.port)
        return 0

    if args.request:
        raw = args.request.read_text(encoding="utf-8")
    else:
        raw = sys.stdin.read()
    request = json.loads(raw.lstrip("\ufeff") or "{}")
    print(json.dumps(handle(core, request), ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
