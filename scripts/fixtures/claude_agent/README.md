# stream-json parser fixtures

Provenance matters here: a parser tested only against invented data proves nothing about
the real CLI. Keep this table honest as fixtures are added.

| File | Provenance | What it covers |
|---|---|---|
| `clean_run.jsonl` | **Real capture**, CLI 2.1.219, `claude-haiku-4-5-20251001`, exit 0 | `system/init` → `rate_limit_event` → `system/thinking_tokens` ×4 → `assistant` ×2 → `result/success`. Final text `"READY"`, `total_cost_usd` 0.0097722 |
| `rate_limited.jsonl` | **Real capture**, same build, exit 1 | Monthly spend limit hit. `api_error_status: 429`, `terminal_reason: "api_error"`, `rate_limit_info.status: "rejected"` — **and `subtype: "success"` anyway** |
| `truncated.jsonl` | Derived — `clean_run.jsonl` cut mid-line | Partial trailing line must be classified, not raise |
| `with_subagents.jsonl` | **Synthesized** from the real shapes above | Main-thread assistant (parent_tool_use_id null) calls `Task`; a subagent assistant event follows with non-null `parent_tool_use_id`. Exercises call-tree reconstruction: the synthesized `tool_calls` keep the main-thread call, the subagent message is recorded separately and never raises |
| `unknown_event.jsonl` | **Synthesized** from the real shapes above | Two unrecognized event types (`debug_overlay`, `experimental`) interleaved with real ones. The typed layer preserves them verbatim in `unknown` and skips them; classification still succeeds on the real `result` event |

The synthesized fixtures are not captures: the CLI has not been observed to emit
`debug_overlay` or `experimental`. They exist only to pin the parser's contract
that unknown types never raise and never affect outcome. If the CLI ever emits
those names for real, replace them here and move the row to "real capture".

## The trap these fixtures exist to catch

`rate_limited.jsonl` reports `subtype: "success"` on a run that failed outright. **Never
classify on `subtype`.** Use `is_error`, `terminal_reason` and `api_error_status`.
