#!/usr/bin/env python3
"""NaijaHindsight web UI server — Python standard library only.

    python3 serve.py            # http://localhost:8765
    python3 serve.py --port 9000

Serves frontend/index.html and a small JSON API wrapping the real
engine (backend/src/naijahindsight/engine.py). The human approval gate
is genuine: POST /api/investigate runs the engine in a thread that
blocks inside the engine's `approve` callback; nothing commits and no
postmortem is saved until POST /api/approve releases it.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "backend" / "src"))

from naijahindsight.engine import ASSETS, EDGES, Memory, investigate  # noqa: E402

MEMORY_PATH = Path(os.environ.get(
    "NAIJAHINDSIGHT_MEMORY", ROOT / ".naijahindsight" / "memory.json"))
FRONTEND = ROOT / "frontend" / "index.html"

# Pending investigations blocked at the human gate, by session id.
_sessions: dict = {}
_sessions_lock = threading.Lock()


def _memory() -> Memory:
    return Memory(MEMORY_PATH)


def start_investigation(text: str) -> dict:
    """Run the engine until it blocks at the human gate; return snapshot."""
    session_id = uuid.uuid4().hex[:12]
    gate_reached = threading.Event()
    decision_made = threading.Event()
    state = {"snapshot": None, "result": None, "error": None,
             "approved": False}

    def before_gate(res):
        # Deep-copy via JSON so later mutation doesn't leak into snapshot.
        state["snapshot"] = json.loads(json.dumps(res.to_dict()))
        gate_reached.set()

    def approve(actions):
        # The engine thread genuinely waits here for the human.
        decision_made.wait(timeout=3600)
        return state["approved"]

    def run():
        try:
            res = investigate(text, _memory(), approve,
                              before_gate=before_gate)
            state["result"] = res.to_dict()
        except Exception as exc:  # surfaced to the client, not swallowed
            state["error"] = f"{type(exc).__name__}: {exc}"
        finally:
            gate_reached.set()

    thread = threading.Thread(target=run, daemon=True)
    with _sessions_lock:
        _sessions[session_id] = {"state": state, "thread": thread,
                                 "decision_made": decision_made}
    thread.start()
    if not gate_reached.wait(timeout=15):
        raise TimeoutError("investigation did not reach the human gate")
    if state["error"]:
        with _sessions_lock:
            _sessions.pop(session_id, None)
        raise RuntimeError(state["error"])
    return {"session_id": session_id, "status": "awaiting_approval",
            "result": state["snapshot"]}


def decide(session_id: str, approved: bool) -> dict:
    with _sessions_lock:
        session = _sessions.pop(session_id, None)
    if session is None:
        raise KeyError("unknown or already-decided session")
    session["state"]["approved"] = bool(approved)
    session["decision_made"].set()
    session["thread"].join(timeout=15)
    if session["thread"].is_alive():
        raise TimeoutError("investigation did not finish after decision")
    if session["state"]["error"]:
        raise RuntimeError(session["state"]["error"])
    return {"session_id": session_id,
            "status": "approved" if approved else "rejected",
            "result": session["state"]["result"],
            "memory": _memory().load()}


class Handler(BaseHTTPRequestHandler):
    server_version = "NaijaHindsight/1.0"

    def log_message(self, fmt, *args):  # keep terminal clean
        sys.stderr.write("%s - %s\n" % (self.address_string(), fmt % args))

    def _send_json(self, payload, status=200):
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self):
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        return json.loads(self.rfile.read(length) or b"{}")

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            body = FRONTEND.read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/api/catalog":
            self._send_json({
                "assets": [{"id": a.id, "name": a.name, "type": a.type,
                            "owner": a.owner, "criticality": a.criticality,
                            "description": a.description} for a in ASSETS],
                "edges": [list(e) for e in EDGES],
                "note": "Bundled sample catalog standing in for a live "
                        "DataHub catalog.",
            })
        elif self.path == "/api/memory":
            self._send_json({"memory": _memory().load()})
        else:
            self._send_json({"error": "not found"}, 404)

    def do_POST(self):
        try:
            payload = self._read_json()
            if self.path == "/api/investigate":
                text = (payload.get("text") or "").strip()
                if not text:
                    return self._send_json(
                        {"error": "incident text is required"}, 400)
                self._send_json(start_investigation(text))
            elif self.path == "/api/approve":
                self._send_json(decide(payload.get("session_id", ""),
                                       bool(payload.get("approved"))))
            elif self.path == "/api/memory/reset":
                if MEMORY_PATH.exists():
                    MEMORY_PATH.unlink()
                self._send_json({"memory": []})
            else:
                self._send_json({"error": "not found"}, 404)
        except KeyError as exc:
            self._send_json({"error": str(exc)}, 404)
        except (ValueError, RuntimeError, TimeoutError) as exc:
            self._send_json({"error": str(exc)}, 500)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--host", default="127.0.0.1")
    args = parser.parse_args(argv)
    server = ThreadingHTTPServer((args.host, args.port), Handler)
    print(f"🇳🇬 NaijaHindsight UI: http://{args.host}:{args.port}")
    print(f"   memory: {MEMORY_PATH}")
    print("   Ctrl+C to stop.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
