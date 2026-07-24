# stream-json parser fixtures

Provenance matters here: a parser tested only against invented data proves nothing about
the real CLI. Keep this table honest as fixtures are added.

| File | Provenance | What it covers |
|---|---|---|
| `clean_run.jsonl` | **Real capture**, CLI 2.1.219, `claude-haiku-4-5-20251001`, exit 0 | `system/init` → `rate_limit_event` → `system/thinking_tokens` ×4 → `assistant` ×2 → `result/success`. Final text `"READY"`, `total_cost_usd` 0.0097722 |
| `rate_limited.jsonl` | **Real capture**, same build, exit 1 | Monthly spend limit hit. `api_error_status: 429`, `terminal_reason: "api_error"`, `rate_limit_info.status: "rejected"` — **and `subtype: "success"` anyway** |
| `truncated.jsonl` | Derived — `clean_run.jsonl` cut mid-line | Partial trailing line must be classified, not raise |

Still needed (synthesize from the real shapes above, and record them here as synthesized):

- `with_subagents.jsonl` — `parent_tool_use_id` non-null, for call-tree reconstruction
- `unknown_event.jsonl` — an unrecognized `type`, preserved raw and skipped by the typed layer

## The trap these fixtures exist to catch

`rate_limited.jsonl` reports `subtype: "success"` on a run that failed outright. **Never
classify on `subtype`.** Use `is_error`, `terminal_reason` and `api_error_status`.
