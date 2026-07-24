#!/usr/bin/env python3
"""Balatro game orchestrator for the Claude Code backend.

Spawns BalatroBot, waits for health, renders the default strategy prompt, then
drives one persistent Claude Code session through the claude_mcp_balatro.py
MCP bridge. The loop lives inside Claude Code's agent loop — its context
compaction stands in for MEMORY.md.jinja. That architectural difference IS
the harness effect this backend exists to measure.

Reuses StrategyManager (from vendor .venv, which has jinja2) for rendering
STRATEGY.md → --append-system-prompt-file. Reuses the spawn/health-poll pattern
from balatrobot/manager.py.
"""
from __future__ import annotations

import json, os, subprocess, sys, time, urllib.request, uuid as _uuid
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor"
BALATROLLM = VENDOR / "balatrollm" / "src"
BALATROBOT = VENDOR / "balatrobot" / "src"
STRATEGY_DIR = BALATROLLM / "balatrollm" / "strategies"
HEALTH_TIMEOUT = 30.0
HEALTH_POLL = 0.5


def wait_for_health(host: str = "127.0.0.1", port: int = 12346,
                    timeout: float = HEALTH_TIMEOUT) -> bool:
    """Poll the BalatroBot JSON-RPC health endpoint. Returns True when the
    game reports status 'ok', or False on timeout. Pattern from
    balatrobot/manager.py:_wait_for_health."""
    url = f"http://{host}:{port}/"
    payload = {"jsonrpc": "2.0", "method": "health", "params": {}, "id": 1}
    req = urllib.request.Request(url, data=json.dumps(payload).encode(),
                                  headers={"Content-Type": "application/json"})
    start = time.perf_counter()
    while time.perf_counter() - start < timeout:
        try:
            with urllib.request.urlopen(req, timeout=2.0) as r:
                data = json.loads(r.read())
                if data.get("result", {}).get("status") == "ok":
                    return True
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(HEALTH_POLL)
    return False


def prepare_strategy_prompt(run_dir: Path, strategy: str = "default") -> Path:
    """Render the default STRATEGY.md.jinja into a static prompt file so
    Claude Code picks it up via --append-system-prompt-file. Returns the path
    to the rendered prompt file.

    jinja2 is in the vendor .venv — we shell out to a helper script that
    imports StrategyManager from that venv."""
    prompt_file = run_dir / "strategy_prompt.md"
    if prompt_file.exists():
        return prompt_file
    # Write a helper script that runs under the vendor .venv
    helper = _write_render_helper(run_dir, strategy, prompt_file)
    venv_python = _find_vendor_python()
    result = subprocess.run([venv_python, str(helper)], capture_output=True,
                           text=True, timeout=30, cwd=str(ROOT))
    if result.returncode != 0:
        raise RuntimeError(f"Failed to render Balatro strategy: {result.stderr.strip()}")
    if not prompt_file.exists():
        raise RuntimeError("Strategy prompt file was not produced by the render helper")
    return prompt_file


def _write_render_helper(run_dir: Path, strategy: str, output: Path) -> Path:
    """Write a temporary script that imports StrategyManager from the vendor
    .venv and renders the strategy template to a file."""
    helper = run_dir / "_render_strategy.py"
    helper.write_text(f'''
import sys
sys.path.insert(0, {str(BALATROLLM)!r})
sys.path.insert(0, {str(BALATROBOT)!r})
from balatrollm.strategy import StrategyManager
mgr = StrategyManager({strategy!r})
text = mgr.render_strategy({{}})
with open({str(output)!r}, "w", encoding="utf-8") as f:
    f.write(text)
print("Strategy rendered:", {str(output)!r})
''', encoding="utf-8")
    return helper


def _find_vendor_python() -> str:
    """Find a venv Python to run the vendor StrategyManager import."""
    candidates = [
        ROOT / ".venv" / "Scripts" / "python.exe",
        ROOT / "vendor" / ".venv" / "Scripts" / "python.exe",
    ]
    for c in candidates:
        if c.exists():
            return str(c)
    # Fall back to the current interpreter if vendor packages are on its path
    return sys.executable


def play_game(cfg: dict, seed: str, deck: str, stake: str,
              host: str = "127.0.0.1", port: int = 12346,
              run_dir: Path | None = None) -> dict[str, Any]:
    """Orchestrate one Balatro game through a persistent Claude Code session.

    Returns a result dict compatible with the result row schema so section J
    rows carry the same fields as A–I rows. Raises RuntimeError if the game
    is not reachable after the health timeout.

    The caller is responsible for managing BalatroBot lifecycle
    (start/stop the game process before/after the call).
    """
    if not wait_for_health(host, port, HEALTH_TIMEOUT):
        raise RuntimeError(
            f"BalatroBot not reachable at {host}:{port} within {HEALTH_TIMEOUT}s. "
            "Start a BalatroBot instance before calling play_game().")

    from lmqs import CLAUDE_BIN

    cc = cfg.get("claude_code", {})
    session_id = str(_uuid.uuid4())

    strategy_prompt_file = None
    if run_dir:
        try:
            strategy_prompt_file = prepare_strategy_prompt(run_dir)
        except Exception as e:
            # Strategy unavailable — continue without it; the harness prompt
            # includes the game rules anyway.
            sys.stderr.write(f"claude_balatro: strategy prompt skipped: {e}\n")

    # Build the MCP config pointing at the Balatro bridge
    mcp_server = Path(__file__).resolve().parent / "claude_mcp_balatro.py"
    mcp_cfg_path = run_dir / "mcp_balatro.json" if run_dir else None
    if mcp_cfg_path and not mcp_cfg_path.exists():
        cfg_data = {"mcpServers": {"balatro": {
            "command": sys.executable, "args": [str(mcp_server)],
            "env": {"LMQS_BALATRO_HOST": host, "LMQS_BALATRO_PORT": str(port)}}}}
        mcp_cfg_path.parent.mkdir(parents=True, exist_ok=True)
        mcp_cfg_path.write_text(json.dumps(cfg_data, indent=2))

    prompt = (f"Start a new Balatro game with seed {seed}, deck {deck.upper()}, "
              f"stake {stake.upper()}. Use the gamestate tool to see the current "
              f"state, then use the available tools to play each hand and make "
              f"shop decisions. Play to win — manage your resources, choose good "
              f"poker hands, and make strategic purchases.\n\n"
              f"Important: call gamestate first to get the initial state."
              f"Then continue playing turn by turn until the game ends.")

    from claude_agent import _PersistentDriver, _scrub_env, _make_cwd, parse_stream, \
        _synthesize, _persist_artifacts, _maybe_clean_cwd, _build_argv_persistent

    # For Balatro, the model needs all game tools plus the standard editor tools
    cc_balatro = dict(cc)
    cc_balatro["allowed_tools"] = (cc.get("allowed_tools") or ["Read", "Edit", "Bash"]) + ["mcp__balatro__*"]

    # Section J depends on MCP — skip safe-mode
    if not cc.get("use_bare"):
        cc_balatro["use_safe_mode"] = False

    stem = f"balatro_{seed}_{deck}_{stake}"
    cwd = _make_cwd(run_dir, stem) if run_dir else Path(os.getcwd())
    argv = _build_argv_persistent(cc_balatro, session_id, section="J", run=run_dir)
    # Inject strategy prompt file if available
    if strategy_prompt_file:
        argv += ["--append-system-prompt-file", str(strategy_prompt_file)]

    env = _scrub_env(cfg, cc_balatro)

    timeout_s = float(cc.get("wall_clock_timeout_seconds", 3600))
    # Balatro games can run for many rounds — 1 hour default ceiling.

    started = time.perf_counter()
    driver = _PersistentDriver(argv, cwd, env, timeout_s)
    all_events, timed_out, exit_code, terminal_status = driver.run([prompt])
    wall_ms = (time.perf_counter() - started) * 1000

    raw = "\n".join(all_events)
    stderr = driver._drain_stderr() if all_events else ""
    parsed = parse_stream(raw)
    outcome = parsed["outcome"]
    if terminal_status == "rejected" and outcome == "truncated":
        outcome = "rate_limited"
    if timed_out:
        outcome = "timeout"

    if run_dir:
        _persist_artifacts(run_dir, stem, raw, stderr, parsed, timed_out, exit_code)
        _maybe_clean_cwd(cc_balatro, cwd, outcome)

    response = _synthesize(parsed, cfg, cc_balatro, argv, exit_code, wall_ms,
                          outcome, session_id, stem, run_dir or ROOT)
    payload = {"backend": "claude_code", "section": "J", "seed": seed,
               "deck": deck, "stake": stake, "session_id": session_id}
    return {"payload": payload, "response": response, "latency_ms": wall_ms,
            "outcome": outcome, "seed": seed, "deck": deck, "stake": stake}


if __name__ == "__main__":
    import argparse
    p = argparse.ArgumentParser()
    p.add_argument("--seed", required=True)
    p.add_argument("--deck", default="RED")
    p.add_argument("--stake", default="WHITE")
    p.add_argument("--host", default="127.0.0.1")
    p.add_argument("--port", type=int, default=12346)
    p.add_argument("--run-dir", type=Path)
    args = p.parse_args()

    DEPLOYS = ROOT / "configs" / "deployment.json"
    cfg = json.loads(DEPLOYS.read_text()) if DEPLOYS.exists() else {"backend": "claude_code", "claude_code": {}}
    cfg["backend"] = "claude_code"

    try:
        result = play_game(cfg, args.seed, args.deck, args.stake,
                          host=args.host, port=args.port, run_dir=args.run_dir)
        print(json.dumps({"outcome": result["outcome"], "seed": result["seed"],
                          "deck": result["deck"], "stake": result["stake"]}, indent=2))
    except RuntimeError as e:
        print(f"ERROR: {e}")
        sys.exit(1)
