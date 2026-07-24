#!/usr/bin/env python3
"""Fake `claude` CLI simulator for testing the persistent stream-json driver.

Reads stream-json user messages from stdin, emits a realistic event sequence
per turn (system/init on first, assistant text, result), then exits on stdin
close. Driven by env vars:
  FAKE_MODE: "persistent" (stream-json in/out) | "oneshot" | "reject" | "crash"
  FAKE_DELAY: seconds to sleep before responding (to test timeout)
  FAKE_TEXT: text to return (default "READY")
"""
import json, os, sys, time

mode = os.environ.get("FAKE_MODE", "persistent")
delay = float(os.environ.get("FAKE_DELAY", "0"))
text = os.environ.get("FAKE_TEXT", "READY")
session = os.environ.get("FAKE_SESSION", "fake-session-0001")

if mode == "crash":
    sys.stderr.write("fake crash\n")
    sys.exit(1)

if mode == "oneshot":
    # one-shot -p: emit init, assistant, result then exit
    time.sleep(delay)
    print(json.dumps({"type": "system", "subtype": "init", "session_id": session,
                      "model": "claude-haiku-4-5-20251001", "apiKeySource": "none",
                      "claude_code_version": "2.1.219", "capabilities": []}), flush=True)
    print(json.dumps({"type": "assistant", "message": {"model": "claude-haiku-4-5-20251001",
              "content": [{"type": "text", "text": text}]}, "parent_tool_use_id": None,
              "session_id": session}), flush=True)
    print(json.dumps({"type": "result", "is_error": False, "terminal_reason": "completed",
              "subtype": "success", "api_error_status": None, "result": text,
              "num_turns": 1, "total_cost_usd": 0.001, "session_id": session,
              "usage": {"input_tokens": 10, "output_tokens": 5},
              "modelUsage": {"claude-haiku-4-5-20251001": {"inputTokens": 10, "outputTokens": 5,
              "costUSD": 0.001}}}), flush=True)
    sys.exit(0)

# persistent mode: read user messages from stdin, respond per turn
first = True
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    try:
        ev = json.loads(line)
    except json.JSONDecodeError:
        continue
    if ev.get("type") != "user":
        continue
    time.sleep(delay)
    if first:
        print(json.dumps({"type": "system", "subtype": "init", "session_id": session,
                          "model": "claude-haiku-4-5-20251001", "apiKeySource": "none",
                          "claude_code_version": "2.1.219", "capabilities": []}), flush=True)
        first = False
    # extract user text
    content = ev.get("message", {}).get("content", [])
    user_text = ""
    for b in content:
        if isinstance(b, dict) and b.get("type") == "text":
            user_text = b.get("text", "")
            break
    # respond with the configured text (or echo for multi-turn variety)
    reply = text if user_text.startswith("Reply") else f"Got: {user_text}"
    print(json.dumps({"type": "assistant", "message": {"model": "claude-haiku-4-5-20251001",
              "content": [{"type": "text", "text": reply}]}, "parent_tool_use_id": None,
              "session_id": session}), flush=True)
    if mode == "reject":
        print(json.dumps({"type": "rate_limit_event",
              "rate_limit_info": {"status": "rejected", "rateLimitType": "five_hour"}}), flush=True)
        break
    print(json.dumps({"type": "result", "is_error": False, "terminal_reason": "completed",
              "subtype": "success", "api_error_status": None, "result": reply,
              "num_turns": 1, "total_cost_usd": 0.001, "session_id": session,
              "usage": {"input_tokens": 10, "output_tokens": 5},
              "modelUsage": {"claude-haiku-4-5-20251001": {"inputTokens": 10, "outputTokens": 5,
              "costUSD": 0.001}}}), flush=True)

sys.exit(0 if mode != "crash" else 1)
