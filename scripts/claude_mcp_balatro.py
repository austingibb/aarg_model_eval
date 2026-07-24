#!/usr/bin/env python3
"""MCP bridge to BalatroBot's JSON-RPC 2.0 HTTP API.

Claude Code plays Balatro through this bridge: one persistent session per game,
with the model fetching game state and issuing actions. The loop lives inside
Claude Code's agent loop — its context compaction stands in for MEMORY.md.jinja.

balatrollm re-prompts per decision with freshly rendered Jinja templates and an
explicit memory window. Under this bridge, the model drives every turn from a
long-running Claude Code session. That difference is not incidental — it IS the
harness effect this backend exists to measure (§9).

stdlib-only: uses urllib to POST to BalatroBot's HTTP JSON-RPC endpoint. The
existing vendor `.venv` has httpx; this module does not need it.

Tools come from vendor/balatrollm/src/balatrollm/strategies/default/TOOLS.json,
keyed by game state. `gamestate` is always available so the model can query the
current state before deciding.
"""
from __future__ import annotations

import json, os, sys, urllib.request
from pathlib import Path
from typing import Any

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "lmqs_balatro"
SERVER_VERSION = "1.0.0"

HOST = os.environ.get("LMQS_BALATRO_HOST", "127.0.0.1")
PORT = int(os.environ.get("LMQS_BALATRO_PORT", "12346"))
TOOLS_PATH = Path(__file__).resolve().parents[1] / "vendor" / "balatrollm" / "src" / "balatrollm" / "strategies" / "default" / "TOOLS.json"


def _load_tools() -> dict:
    if not TOOLS_PATH.exists():
        sys.stderr.write(f"LMQS MCP Balatro: TOOLS.json not found at {TOOLS_PATH}\n")
        return {}
    with open(TOOLS_PATH, encoding="utf-8") as f:
        return json.load(f)


def _gamestate_tool() -> list[dict]:
    """gamestate is always available so the model can query state before acting.
    Added at runtime rather than in TOOLS.json because the file is frozen."""
    return [{"name": "gamestate",
             "description": "Get the current game state snapshot from BalatroBot.",
             "inputSchema": {"type": "object", "properties": {}, "required": []}}]


def _all_tools() -> list[dict]:
    state_tools = _load_tools()
    union: dict[str, dict] = {}
    for state, tools in state_tools.items():
        for t in tools:
            fn = t.get("function", {})
            name = fn.get("name")
            if name and name not in union:
                src = fn.copy()
                # Convert OpenAI shape -> MCP tool shape
                params = src.pop("parameters", {})
                union[name] = {
                    "name": name,
                    "description": src.get("description", ""),
                    "inputSchema": params,
                }
    return list(union.values()) + _gamestate_tool()


def _call_balatro(method: str, params: dict[str, Any] | None = None) -> Any:
    """POST a JSON-RPC 2.0 request to BalatroBot. Returns the result field."""
    payload = {"jsonrpc": "2.0", "method": method,
               "params": params or {}, "id": 1}
    url = f"http://{HOST}:{PORT}/"
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                  headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            data = json.loads(r.read())
    except urllib.error.HTTPError as e:
        return {"error": f"HTTP {e.code}", "message": e.read().decode("utf-8", "replace")}
    except OSError as e:
        return {"error": "connection", "message": str(e)}
    if "error" in data:
        err = data["error"]
        return {"error": err.get("code"), "message": err.get("message"), "name": err.get("data", {}).get("name")}
    return data.get("result", {})


def _execute(name: str, args: dict[str, Any]) -> list[dict[str, Any]]:
    """Execute a single Balatro tool call and return MCP content blocks."""
    result = _call_balatro(name, {k: v for k, v in args.items() if k != "reasoning"})
    return [{"type": "text", "text": json.dumps(result)}]


def handle(request: dict[str, Any]) -> dict[str, Any] | None:
    method = request.get("method")
    req_id = request.get("id")
    params = request.get("params") or {}

    if method == "initialize":
        return {"jsonrpc": "2.0", "id": req_id, "result": {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION}}}

    if method == "notifications/initialized":
        return None

    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": req_id, "result": {"tools": _all_tools()}}

    if method == "tools/call":
        name = params.get("name", "")
        args = params.get("arguments") or {}
        try:
            content = _execute(name, args)
            return {"jsonrpc": "2.0", "id": req_id, "result": {"content": content}}
        except Exception as e:
            return {"jsonrpc": "2.0", "id": req_id, "error": {
                "code": -32000, "message": str(e)}}

    if method == "ping":
        return {"jsonrpc": "2.0", "id": req_id, "result": {}}

    return {"jsonrpc": "2.0", "id": req_id, "error": {
        "code": -32601, "message": f"method not found: {method}"}}


def main() -> None:
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError as e:
            sys.stderr.write(f"LMQS MCP Balatro: bad JSON: {e}\n")
            continue
        response = handle(request)
        if response is not None:
            sys.stdout.write(json.dumps(response) + "\n")
            sys.stdout.flush()


if __name__ == "__main__":
    main()
