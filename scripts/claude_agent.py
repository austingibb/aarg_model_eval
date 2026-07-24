#!/usr/bin/env python3
"""Claude Code subprocess backend for LMQS.

Shells out to the `claude` CLI, parses its `stream-json` event stream, and
synthesizes an OpenAI-shaped response object so the unchanged schedule,
graders and frozen scorer run against it.

A run through this adapter measures the model **plus the Claude Code harness**
— its system prompt, tool definitions, context compaction and subagent
machinery — all of which change with every CLI release. It is not a
measurement of raw model capability and must not be compared directly against
results from a different harness. `claude_cli_version` is captured in every
result row precisely so bucketing can enforce this.

Pricing reference (recorded here so the adapter's author has it to hand):
`claude-opus-5` is $5/$25 per Mtok (thinking on by default, billed as output);
`claude-sonnet-5` is introductory $2/$10 through 2026-08-31, then $3/$15. The
Batch API's 50% discount is unreachable through the CLI — it applies only to
direct Messages API calls.
"""
from __future__ import annotations

import hashlib, json, os, signal, subprocess, threading, time, uuid
from pathlib import Path
from typing import Any

ADAPTER_NAME = "claude_code"
ADAPTER_VERSION = "1.0.0"

# Event types we recognize. Anything else is preserved verbatim in the raw log
# and skipped by the typed layer — never raised on.
_TYPE_INIT = "system"
_TYPE_RESULT = "result"


def parse_stream(text: str) -> dict[str, Any]:
    """Parse a stream-json document (newline-delimited JSON) into a typed summary.

    Never raises on unknown/malformed lines. Classification uses is_error +
    terminal_reason + api_error_status — **never subtype**, which is "success"
    even on hard failures (see the rate_limited fixture trap).
    """
    init = None
    result = None
    assistant: list[dict] = []
    subagent: list[dict] = []
    rate_limit_events: list[dict] = []
    unknown: list[dict] = []
    partial_lines: list[str] = []
    raw_count = 0
    for line in text.splitlines():
        if not line.strip():
            continue
        raw_count += 1
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            # Truncated trailing line (process killed mid-write). Preserve raw,
            # do not raise — the typed layer simply has nothing to type here.
            partial_lines.append(line)
            continue
        t = ev.get("type")
        if t == _TYPE_INIT and ev.get("subtype") == "init":
            init = ev
        elif t == _TYPE_RESULT:
            result = ev
        elif t == "assistant":
            (subagent if ev.get("parent_tool_use_id") else assistant).append(ev)
        elif t == "rate_limit_event":
            rate_limit_events.append(ev)
        elif t == _TYPE_INIT:
            pass  # system subtypes like thinking_tokens: harmless, ignore
        else:
            unknown.append(ev)
    text_out = _extract_text(result, assistant)
    tool_uses = _extract_tool_uses(assistant)
    outcome = _classify(result)
    return {
        "init": init,
        "result": result,
        "assistant": assistant,
        "subagent": subagent,
        "rate_limit_events": rate_limit_events,
        "unknown": unknown,
        "partial_lines": partial_lines,
        "raw_count": raw_count,
        "text": text_out,
        "tool_uses": tool_uses,
        "outcome": outcome,
        "terminal_reason": result.get("terminal_reason") if result else None,
        "session_id": (result or {}).get("session_id") or (init or {}).get("session_id"),
    }


def _extract_text(result: dict | None, assistant: list[dict]) -> str:
    # `result.result` is authoritative over reassembling text blocks.
    if result and isinstance(result.get("result"), str) and result["result"]:
        return result["result"]
    parts = []
    for ev in assistant:
        msg = ev.get("message") or {}
        for block in msg.get("content") or []:
            if isinstance(block, dict) and block.get("type") == "text" and block.get("text"):
                parts.append(block["text"])
    return "\n".join(parts)


def _extract_tool_uses(assistant: list[dict]) -> list[dict]:
    """OpenAI-shaped tool_calls, main conversation only (parent_tool_use_id null).

    `arguments` is a JSON string, matching the wire format the grader parses
    at lmqs.py (auto_grade -> tool_call_validator). The MCP bridge strips the
    `mcp__lmqs__` prefix before these reach the grader (§8).
    """
    calls = []
    for ev in assistant:
        msg = ev.get("message") or {}
        for block in msg.get("content") or []:
            if not (isinstance(block, dict) and block.get("type") == "tool_use"):
                continue
            inp = block.get("input")
            calls.append({
                "id": block.get("id"),
                "type": "function",
                "function": {
                    "name": block.get("name"),
                    "arguments": inp if isinstance(inp, str) else json.dumps(inp or {}),
                },
            })
    return calls


def _classify(result: dict | None) -> str:
    """Outcome from the result event. Timeout is decided by the harness wall
    clock, not here — on timeout no result event is produced at all."""
    if result is None:
        return "truncated"  # incomplete stream (killed mid-write or truncated)
    if result.get("is_error"):
        if result.get("api_error_status") == 429 or result.get("terminal_reason") == "api_error" and result.get("api_error_status") == 429:
            return "rate_limited"
        return "crash"
    if result.get("permission_denials"):
        return "tool_denied"
    return "success"


def _join_messages(messages: list[dict]) -> str:
    """Flatten OpenAI messages into a single prompt string for one-shot `-p`.

    Every suite prompt is user-role only; the harness keeps its own system
    prompt (that is the harness effect this backend measures), so we never
    override the system prompt with the benchmark text.
    """
    parts = [m.get("content", "") for m in messages if m.get("role") == "user"]
    return "\n\n".join(p for p in parts if p)


def _scrub_env(cfg: dict, cc: dict) -> dict:
    """Child environment. Subscription route MUST NOT carry ANTHROPIC_API_KEY —
    Claude Code prioritizes it over an authenticated subscription, so a leaked
    global export would silently redirect interactive sessions onto API billing."""
    env = os.environ.copy()
    route = cc.get("auth_route", "subscription")
    if route == "api_key":
        key = os.environ.get(cfg.get("api_key_env", ""))
        if key:
            env["ANTHROPIC_API_KEY"] = key
    else:
        env.pop("ANTHROPIC_API_KEY", None)
    return env


def _build_argv(cfg: dict, cc: dict, prompt: str, session_id: str) -> list[str]:
    from lmqs import CLAUDE_BIN
    argv = [CLAUDE_BIN, "-p", prompt, "--output-format", "stream-json", "--verbose"]
    if cc.get("model"):
        argv += ["--model", cc["model"]]
    argv += ["--session-id", session_id, "--permission-mode", cc.get("permission_mode", "dontAsk")]
    if cc.get("allowed_tools"):
        argv += ["--allowedTools", ",".join(cc["allowed_tools"])]
    if cc.get("max_turns") is not None:
        argv += ["--max-turns", str(cc["max_turns"])]
    if cc.get("max_budget_usd") is not None:
        argv += ["--max-budget-usd", str(cc["max_budget_usd"])]
    # Isolation, cheapest first: clean cwd -> setting-sources "" -> strict-mcp ->
    # safe_mode (subscription) or bare (api_key). The bare/safe-mode choice is
    # mutually exclusive; bare is the auth-constrained minimal mode.
    if cc.get("use_bare"):
        argv += ["--bare"]
    elif cc.get("use_safe_mode"):
        argv += ["--safe-mode"]
    argv += ["--setting-sources", ""]
    if cc.get("forward_subagent_text"):
        argv += ["--forward-subagent-text"]
    if cc.get("append_system_prompt"):
        argv += ["--append-system-prompt", cc["append_system_prompt"]]
    if cc.get("append_system_prompt_file"):
        argv += ["--append-system-prompt-file", cc["append_system_prompt_file"]]
    return argv


def _kill_tree(proc: subprocess.Popen) -> None:
    """Windows SIGTERM->143 contract does not hold: Popen.terminate() maps to
    TerminateProcess (no turn abort, no SessionEnd hooks). Try CTRL_BREAK_EVENT
    first, then escalate to taskkill /T /F — the ladder server/index.js uses."""
    if proc.poll() is not None:
        return
    if os.name == "nt":
        try:
            proc.send_signal(signal.CTRL_BREAK_EVENT)
        except Exception:
            pass
        try:
            proc.wait(timeout=2)
            return
        except subprocess.TimeoutExpired:
            pass
        try:
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                           capture_output=True, timeout=10)
        except Exception:
            pass
    else:
        proc.terminate()
        try:
            proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            proc.kill()


def _spawn_and_collect(argv: list[str], timeout_s: float, cwd: Path, env: dict
                       ) -> tuple[str, str, int | None, bool]:
    """Spawn with CREATE_NEW_PROCESS_GROUP; read stdout/stderr on separate
    threads (never communicate() on a live stream — Claude Code waits up to 30s
    for a backed-up consumer before exiting). stdin from null (one-shot `-p`
    stalls 3s on stdin otherwise)."""
    out_buf: list[bytes] = []
    err_buf: list[bytes] = []
    creation = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
    proc = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                           stderr=subprocess.PIPE, cwd=str(cwd), env=env,
                           creationflags=creation)
    def reader(stream, buf):
        for chunk in iter(lambda: stream.read(8192), b""):
            buf.append(chunk)
        stream.close()
    to = threading.Thread(target=reader, args=(proc.stdout, out_buf), daemon=True); to.start()
    te = threading.Thread(target=reader, args=(proc.stderr, err_buf), daemon=True); te.start()
    timed_out = False
    try:
        proc.wait(timeout=timeout_s)
    except subprocess.TimeoutExpired:
        timed_out = True
        _kill_tree(proc)
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            pass
    to.join(timeout=5); te.join(timeout=5)
    stdout = b"".join(out_buf).decode("utf-8", "replace")
    stderr = b"".join(err_buf).decode("utf-8", "replace")
    return stdout, stderr, proc.returncode, timed_out


def _make_cwd(run: Path, stem: str) -> Path:
    """Per-case fresh directory, git init'd, with no CLAUDE.md. Not theoretical
    — vendor/balatrollm/CLAUDE.md exists in this repo and would be auto-discovered."""
    cwd = run / "agent_cwd" / stem
    cwd.mkdir(parents=True, exist_ok=True)
    if not (cwd / ".git").exists():
        subprocess.run(["git", "init", "-q"], cwd=str(cwd), capture_output=True)
    return cwd


def _synthesize(parsed: dict, cfg: dict, cc: dict, argv: list[str], exit_code: int | None,
                wall_ms: float, outcome: str, session_id: str, stem: str, run: Path) -> dict:
    init = parsed["init"]
    result = parsed["result"] or {}
    usage = result.get("usage") or {}
    model_usage = result.get("modelUsage") or {}
    rle = parsed["rate_limit_events"]
    finish = "tool_calls" if parsed["tool_uses"] else "stop"
    response = {
        "choices": [{"index": 0, "message": {"role": "assistant",
                     "content": parsed["text"], "tool_calls": parsed["tool_uses"]},
                     "finish_reason": finish}],
        "usage": {"prompt_tokens": usage.get("input_tokens"),
                  "completion_tokens": usage.get("output_tokens")},
        "model": cc.get("model"),
        "_claude": {
            "adapter_name": ADAPTER_NAME,
            "adapter_version": ADAPTER_VERSION,
            "claude_cli_version": cfg.get("claude_cli_version"),
            "auth_route": cc.get("auth_route", "subscription"),
            "api_key_source": init.get("apiKeySource") if init else None,
            "model_requested": cc.get("model"),
            "model_reported": init.get("model") if init else (result.get("model")),
            "claude_flags": argv,
            "working_dir": str(run / "agent_cwd" / stem),
            "exit_code": exit_code,
            "outcome": outcome,
            "terminal_reason": parsed["terminal_reason"],
            "wall_clock_ms": wall_ms,
            "total_cost_usd": result.get("total_cost_usd"),
            "cost_by_model": model_usage,
            "session_id": session_id,
            "turn_count": result.get("num_turns"),
            "tool_call_count": len(parsed["tool_uses"]),
            "raw_jsonl_path": f"raw/agent/{stem}.jsonl",
            "trajectory_path": f"raw/trajectories/{stem}.json",
            "rate_limit_events": {"count": len(rle), "last": rle[-1] if rle else None},
        },
    }
    return response


def request(cfg: dict, messages: list[dict], seed: int, tools: dict | None = None,
            ctx: dict | None = None) -> tuple[dict, dict, float]:
    """One-shot Claude Code backend. Returns the same (payload, response, latency)
    three-tuple as lmqs.request(); `response` is synthesized into OpenAI shape so
    text_of()/calls_of()/auto_grade()/the frozen scorer all run unchanged.

    `tools` is ignored here: Claude Code cannot accept arbitrary OpenAI tool
    schemas. Section G surfaces them as an MCP server instead (claude_mcp_lmqs.py).
    `ctx` carries {"run": Path, "stem": str} for artifact paths.
    """
    if ctx is None:
        raise RuntimeError("claude_agent.request requires ctx with run/stem")
    cc = cfg.get("claude_code", {})
    run: Path = ctx["run"]
    stem = ctx["stem"]
    session_id = str(uuid.uuid4())
    cwd = _make_cwd(run, stem)
    prompt = _join_messages(messages)
    argv = _build_argv(cfg, cc, prompt, session_id)
    env = _scrub_env(cfg, cc)
    timeout_s = float(cc.get("wall_clock_timeout_seconds", 900))
    # Wall-clock timeout must exceed the 10-minute background-subagent ceiling.
    started = time.perf_counter()
    stdout, stderr, exit_code, timed_out = _spawn_and_collect(argv, timeout_s, cwd, env)
    wall_ms = (time.perf_counter() - started) * 1000
    # Persist two artifacts per case: raw bytes (source of truth) + parsed trajectory.
    raw_path = run / "raw" / "agent" / f"{stem}.jsonl"
    raw_path.parent.mkdir(parents=True, exist_ok=True)
    raw_path.write_text(stdout, encoding="utf-8")
    parsed = parse_stream(stdout)
    if stderr.strip():
        (run / "raw" / "agent" / f"{stem}.stderr.log").write_text(stderr, encoding="utf-8")
    traj_path = run / "raw" / "trajectories" / f"{stem}.json"
    traj_path.parent.mkdir(parents=True, exist_ok=True)
    traj = dict(parsed)
    traj["_stderr"] = stderr
    traj["_timed_out"] = timed_out
    traj["_exit_code"] = exit_code
    traj_path.write_text(json.dumps(traj, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
                         encoding="utf-8")
    outcome = "timeout" if timed_out else parsed["outcome"]
    response = _synthesize(parsed, cfg, cc, argv, exit_code, wall_ms, outcome, session_id, stem, run)
    _maybe_clean_cwd(cc, cwd, outcome)
    payload = {"backend": "claude_code", "prompt": prompt, "session_id": session_id,
               "argv": argv, "seed": seed}
    return payload, response, wall_ms


def _maybe_clean_cwd(cc: dict, cwd: Path, outcome: str) -> None:
    """retain_working_dirs: "on_failure" (default) cleans on success, retains on
    failure; "always" retains; "never" cleans unconditionally. The cwd is an
    isolation scratch dir, git-init'd and CLAUDE.md-free; it is not evidence."""
    mode = cc.get("retain_working_dirs", "on_failure")
    if mode == "always":
        return
    if mode == "never":
        clean = True
    else:  # on_failure
        clean = outcome == "success"
    if clean:
        import shutil
        shutil.rmtree(cwd, ignore_errors=True)


def strip_mcp_prefix(tool_calls: list[dict]) -> list[dict]:
    """Section G: rebuild tool_calls from MCP names, stripping the mcp__lmqs__
    prefix so auto_grade() sees the bare function name the grader expects."""
    out = []
    for c in tool_calls:
        fn = c.get("function", {})
        name = fn.get("name") or ""
        if name.startswith("mcp__lmqs__"):
            name = name[len("mcp__lmqs__"):]
        out.append({"id": c.get("id"), "type": "function",
                    "function": {"name": name, "arguments": fn.get("arguments", "{}")}})
    return out
