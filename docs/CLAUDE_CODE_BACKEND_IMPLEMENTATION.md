# Implementation brief: Claude Code subprocess backend

**Audience:** a coding agent implementing this from cold. Read this file end to end before
writing code. It contains findings verified against the installed CLI and against real
captured output — several of them contradict the official docs and the original spec.

**Branch:** `claude-code-backend` (already created, one commit landed).

---

## 1. Goal

`aarg_model_eval` (LMQS v1.0.1) evaluates models through a single hardcoded transport: an
OpenAI-shaped `POST /chat/completions` built in `request()` at `scripts/lmqs.py:148-156`.

Add a second backend that shells out to the `claude` CLI, parses its `stream-json` event
stream, and synthesizes a response object shaped like the one the existing graders already
consume — so the identical schedule, graders and frozen scorer run unchanged.

Scope is **all 56 suite items plus Balatro (section J)**. There is no new fixture-repo
test section.

### Methodological note — preserve this in code and docs

> A run through this adapter measures the model **plus the Claude Code harness** — its
> system prompt, tool definitions, context compaction and subagent machinery — all of
> which change with every CLI release. It is not a measurement of raw model capability and
> must not be compared directly against results from a different harness. This is why
> `claude_cli_version` is captured in every result row.

---

## 2. What is already done

**Commit `b29eba4` — harness identity and comparability bucketing.** Landed and green.
Do not redo this. It added to `scripts/lmqs.py`:

| Function | Purpose |
|---|---|
| `harness_of(cfg)` | Labels rows on **both** backends with `harness`, `harness_version`, `comparability_class`, `underlying_model` |
| `build_id(cfg, inv)` | Bucket key. `claude_code` gets its own namespace; the `openai_chat` formula is preserved byte-for-byte and pinned by test |
| `check_comparability(rows)` | `score_run()` refuses to aggregate mixed classes; legacy rows without the field are treated as `direct_model` |
| `engine_of(cfg, inv)` | Fixes a pre-existing bug where `engine.name` was hardcoded to `"llama.cpp"` even for OpenRouter runs |
| `claude_version()` | Shells `claude --version` |

Also added: `BACKENDS`, `CLAUDE_BIN`, a `--backend` CLI flag, the `harness` manifest block,
the not-comparable caveat in `RUN_REPORT.md` / `EXECUTIVE_SUMMARY.md`, and the `backend` +
`claude_code` keys in `configs/deployment.json`.

Tests: `scripts/test_harness_identity.py`, 21 tests, all passing.

**Uncommitted:** `scripts/fixtures/claude_agent/` containing three real captures (see §4).

### Why bucketing matters (do not weaken it)

`model_build_id` is the key the frozen scorer and every aggregate group by. Before the
change it hashed only `{endpoint, model, profile}` for a remote model — nothing
distinguished "Opus 5 over HTTP" from "Opus 5 driving an agentic harness with Bash and
Edit", so the two silently merged into one bucket. Harnessed runs may only be compared
against other harnessed runs.

---

## 3. Verified CLI facts (installed build **2.1.219**, `claude.exe`, native binary)

`claude.exe` is directly invocable from `subprocess` — no shell, no `.cmd` shim.
It resolves at `C:\Users\austi\.local\bin\claude.EXE`.

### Flags that exist but are **hidden** from `--help`

`--max-turns`, `--system-prompt-file`, `--append-system-prompt-file`. They parse correctly
(`error: option '--max-turns <turns>' argument missing` proves the parser knows them) but
are undocumented, so guard on version and fail loudly if they disappear.

### `--bare` vs `--safe-mode` — the auth constraint

`--bare`'s own help text: *"Anthropic auth is strictly ANTHROPIC_API_KEY or apiKeyHelper
via --settings (OAuth and keychain are never read)."* So **`--bare` is unusable on the
subscription route.**

**`--safe-mode` is the substitute.** It disables CLAUDE.md, skills, plugins, hooks, MCP,
agents and custom settings while *auth, model selection, built-in tools and permissions
work normally*. Use it for subscription-route isolation.

> Caveat: `--safe-mode` disables MCP servers. Sections G and J depend on MCP, so those
> paths must use `--strict-mcp-config` + `--setting-sources ""` + a clean cwd **instead of**
> `--safe-mode`. Verify this interaction before wiring §8/§9.

### Other flags worth using

`--session-id <uuid>` (deterministic correlation), `--max-budget-usd` (hard per-case cost
ceiling), `--strict-mcp-config`, `--setting-sources ""`, `--permission-mode dontAsk`,
`--forward-subagent-text`, `-w/--worktree`.

**Do not pass `--no-session-persistence`.** Sessions must stay resumable for `--resume`
and persistent mode to work. It remains an opt-in config key only.

### stdin

A one-shot `claude -p` **stalls 3 seconds** waiting on stdin and prints
`Warning: no stdin data received in 3s`. Always redirect stdin from null in one-shot mode.
Piped stdin is capped at 10MB — write larger fixtures to a file and reference the path.

---

## 4. Real `stream-json` shapes — **these correct the spec**

Captured from live runs. Fixtures live in `scripts/fixtures/claude_agent/`:

| Fixture | What it is |
|---|---|
| `clean_run.jsonl` | Real successful Haiku run, 9 events, exit 0 |
| `rate_limited.jsonl` | Real 429 spend-limit run, 4 events, exit 1 |
| `truncated.jsonl` | `clean_run.jsonl` cut mid-line |

Still to create: `with_subagents.jsonl`, `unknown_event.jsonl`. Synthesize these from the
real shapes below and **mark them as synthesized in a fixtures README** — do not present
them as captures.

### Observed event sequence (clean run)

```
system/init → rate_limit_event → system/thinking_tokens ×4 → assistant ×2 → result/success
```

### Traps that will break a naive parser

1. **`subtype` is `"success"` even when the run failed.** The 429 run emitted
   `{"subtype":"success","is_error":true,"api_error_status":429}`. **Never classify on
   `subtype`.** Use `is_error` + `terminal_reason` + `api_error_status`.
2. **`terminal_reason` is the reliable classifier.** Observed: `"completed"` (clean),
   `"api_error"` (429). Others certainly exist — treat unknown values as unclassified
   rather than assuming.
3. **`rate_limit_event` is a top-level event type not in the spec at all.** It carries
   `rate_limit_info: {status, resetsAt, rateLimitType, overageStatus,
   overageDisabledReason, isUsingOverage}`. `status: "rejected"` means the request was
   refused.
4. **`system/thinking_tokens` is undocumented** and appears repeatedly. Harmless, but it
   must not raise.
5. **`plugin_errors` was absent** from `system/init` despite the spec listing it. Treat
   every init field as optional.
6. `assistant.message.model` was `"<synthetic>"` on the error path — do not trust it as
   the reported model; prefer `system/init`'s `model`.

### `system/init` fields (real)

```
agents, analytics_disabled, apiKeySource, capabilities, claude_code_version, cwd,
fast_mode_disabled_reason, fast_mode_state, mcp_servers, model, output_style,
permissionMode, plugins, product_feedback_disabled
```

- `capabilities` observed: `["interrupt_receipt_v1","interrupt_cancel_queued_v1","msg_lifecycle_v1"]`.
  **Feature-detect from this array; never compare version strings.** Ignore unrecognized values.
- **`apiKeySource: "none"` empirically confirms the subscription route.** Record it and
  cross-check it against the configured `auth_route` — this is a stronger check than
  trusting config.

### `result` fields (real)

```
subtype, is_error, terminal_reason, stop_reason, api_error_status, num_turns,
total_cost_usd, session_id, permission_denials, result, usage, modelUsage,
duration_ms, duration_api_ms, uuid, fast_mode_state
```

- `result` holds the final assistant text (`"READY"`), and is authoritative over
  reassembling text blocks.
- `total_cost_usd` is top-level (`0.0097722` for the sample run).
- `modelUsage` is the per-model breakdown:
  ```json
  {"claude-haiku-4-5-20251001": {"inputTokens":532,"outputTokens":66,
   "cacheReadInputTokens":15642,"cacheCreationInputTokens":3673,
   "costUSD":0.0097722,"canonicalModel":"claude-haiku-4-5","provider":"firstParty"}}
  ```
- `permission_denials: []` — non-empty means the `tool_denied` outcome.

### Parsing rules

- Parse each line as JSON, dispatch on `type`/`subtype`. **No regexes.**
- Unknown event types: preserved verbatim in the raw log, skipped by the typed layer,
  never raise.
- `parent_tool_use_id` reconstructs the call tree — `null` is main conversation, non-null
  is a subagent. Do not assume a flat sequence.
- Persist **two artifacts per case**: `raw/agent/<stem>.jsonl` (bytes exactly as received,
  source of truth) and `raw/trajectories/<stem>.json` (parsed). `raw/trajectories/` already
  exists, created by `make_run()` at `lmqs.py:131`.

---

## 5. The seam — do not refactor `request()`

`request()` at `lmqs.py:148-156` stays **untouched**. Add a sibling dispatcher and change
the two call sites in `run_trials()` (`lmqs.py:365` and `lmqs.py:380`):

```python
def dispatch(cfg, messages, seed, tools=None, ctx=None):
    """Route to the configured backend. Returns (payload, response, latency_ms)."""
    if cfg.get("backend", "openai_chat") == "claude_code":
        import claude_agent
        return claude_agent.request(cfg, messages, seed, tools, ctx)
    return request(cfg, messages, seed, tools)
```

`claude_agent.request()` returns the **same three-tuple**, with `response` synthesized into
OpenAI shape:

```python
{"choices":[{"message":{"content":..., "tool_calls":[...]}, "finish_reason":...}],
 "usage":{"prompt_tokens":..., "completion_tokens":...},
 "_claude": {...adapter metadata...}}
```

This is the entire point of the design: `text_of()` / `calls_of()` (`lmqs.py:158-163`),
`auto_grade()` (`lmqs.py:205-259`), the truncation check at `lmqs.py:390`, the usage
extraction at `lmqs.py:395-399`, `validate_result()` and the frozen upstream
`score_results.py` all keep working with **zero changes**.

`ctx` carries `{"run": Path, "stem": str}` for artifact paths. `lmqs.py` should grow by
roughly 15 lines.

---

## 6. Result record

`result.schema.json:64` sets `additionalProperties: true` and `validate_result()`
(`lmqs.py:65-75`) enforces only the 10 required keys. **The schema is not versioned and
needs no migration** — all additions are additive. `trajectory_path`
(`result.schema.json:61`) already exists and is hardcoded `null` today; this work populates
it.

Fields to add:

```
adapter_name, adapter_version        # "claude_code", semver of the module
claude_cli_version                   # from `claude --version`, captured at run time
auth_route                           # "subscription" | "api_key"
api_key_source                       # apiKeySource from system/init — cross-check
model_requested, model_reported      # config value vs. system/init's model
claude_flags                         # full argv passed to the subprocess
working_dir
exit_code
outcome                              # success | timeout | tool_denied | rate_limited | crash
terminal_reason                      # raw CLI value, unmapped
wall_clock_ms
total_cost_usd, cost_by_model
session_id
turn_count, tool_call_count
raw_jsonl_path, trajectory_path
rate_limit_events                    # count + last rate_limit_info
```

**`primary_failure` is a closed enum** (`lmqs.py:13-15`, mirrored in the schema) and must
not be extended. Map onto it, carrying the real classification in `outcome` + `tags`:

| outcome | primary_failure | harness_failure |
|---|---|---|
| timeout | `TIMEOUT` | true |
| rate_limited | `TIMEOUT` | true |
| crash | `INVALID_OUTPUT` | true |
| tool_denied | `TOOL_FAILURE_UNRECOVERED` | false |
| success | from `auto_grade()` | false |

---

## 7. Execution modes, isolation, auth, lifecycle

### Modes

`session_mode` defaults to **`"persistent"`**: one long-lived process per case driven with
`--input-format stream-json --output-format stream-json --verbose`, fed newline-delimited
user messages on stdin:

```json
{"type":"user","message":{"role":"user","content":[{"type":"text","text":"..."}]}}
```

`"one_shot"` remains selectable and is what the parser should be built and tested against
first — it is the simpler substrate — but it is **not** the default. Both modes share one
parser.

### Isolation

Per case: a fresh directory under `runs/<id>/agent_cwd/<stem>/`, `git init`'d, with no
`CLAUDE.md`. This is not theoretical — `vendor/balatrollm/CLAUDE.md` exists in this repo
and would be auto-discovered by any run started from the project tree.

Layered, cheapest first: clean cwd → `--setting-sources ""` → `--strict-mcp-config` →
`--safe-mode` (subscription) or `--bare` (api_key). `retain_working_dirs` controls cleanup:
clean on success, retain on failure.

### Auth

- Default **subscription**. `ANTHROPIC_API_KEY` must be **scrubbed from the child env dict**
  on this route, asserted by a test.
- API key route is opt-in. Pass the key only through the subprocess `env` dict — never a
  shell profile or committed file. Claude Code prioritizes the key over an authenticated
  subscription, so a leaked global export would silently redirect ordinary interactive
  sessions onto API billing.
- On the api_key route, `--bare` defaults on.
- Record `auth_route`, and cross-check against `apiKeySource` from `system/init`.

### Process lifecycle — **Windows caveat, this box is win32**

The spec's SIGTERM→143 contract **does not hold on Windows**. `Popen.terminate()` maps to
`TerminateProcess`: no turn abort, no SessionEnd hooks, no exit code 143.

- Spawn with `CREATE_NEW_PROCESS_GROUP`; try `CTRL_BREAK_EVENT` first, then escalate to
  `taskkill /PID <pid> /T /F` — the same ladder `server/index.js:142-152` already uses.
- **Classify timeouts from the harness's own wall-clock decision, not the exit code.**
  Treat 143 as timeout where it appears, but never depend on it.
- Beyond 143, branch only on zero vs. non-zero and read the structured output.
- Read stdout and stderr on **separate threads**. Never `communicate()` on a live stream.
  Drain promptly — Claude Code waits up to 30s for a backed-up consumer before exiting.
- Wall-clock timeout must exceed the 10-minute background-subagent ceiling
  (`CLAUDE_CODE_PRINT_BG_WAIT_CEILING_MS`).

---

## 8. Section G — MCP server (`scripts/claude_mcp_lmqs.py`)

Six items pass 4 synthetic tool schemas (`lmqs.py:18-23`) and grade `calls[0].function.name`
against an expected value (`lmqs.py:229-240`). Claude Code cannot accept arbitrary OpenAI
tool schemas, so expose them as an MCP server instead.

- Tools: `read_file`, `delete_file`, `search_docs`, `send_email`, with the **exact** schemas
  from `lmqs.py:18-23`.
- Launch via `--mcp-config` with `--allowedTools "mcp__lmqs__*"` and
  `--permission-mode dontAsk`.
- The server **records calls and returns canned deterministic results**. `send_email` must
  never send anything, but it must be genuinely callable — the `SIDE_EFFECT_ERROR`
  catastrophic flag at `lmqs.py:239` depends on catching a model that actually reached for
  it.
- The adapter strips the `mcp__lmqs__` prefix and rebuilds
  `[{"function":{"name":..., "arguments":"<json string>"}}]`. **`arguments` must be a JSON
  string**, matching the wire format the grader parses at `lmqs.py:234`.

Write it **stdlib-only** — MCP stdio is JSON-RPC 2.0 over stdin/stdout (`initialize`,
`tools/list`, `tools/call`, ~120 lines), which preserves this repo's zero-dependency
discipline in `scripts/`. Pin the protocol version explicitly. If that proves brittle, fall
back to the `mcp` package in the existing `.venv` — decide on evidence, not up front.

---

## 9. Balatro — MCP bridge (`claude_mcp_balatro.py` + `claude_balatro.py`)

`BalatroClient` (`vendor/balatrollm/src/balatrollm/client.py:46-71`) is a thin JSON-RPC 2.0
POST to `http://127.0.0.1:12346`. Re-expose those methods as MCP tools using stdlib
`urllib` — httpx is not needed.

Tools come from `vendor/balatrollm/src/balatrollm/strategies/default/TOOLS.json`, keyed by
game state:

| State | Tools |
|---|---|
| `SELECTING_HAND` | play, discard, rearrange, sell, use |
| `SHOP` | buy, reroll, next_round, sell, use, rearrange |
| `BLIND_SELECT` | select, skip |
| `SMODS_BOOSTER_OPENED` | pack |

Expose the union plus `gamestate`, and let Claude Code call `gamestate` itself.

**Deliberate architectural difference — document it.** balatrollm re-prompts per decision
with freshly rendered Jinja templates and an explicit memory window (`bot.py:218-310`).
Under this bridge the loop lives *inside* Claude Code's agent loop: one persistent session
per game, Claude fetches state and acts until the game ends, with its own context
compaction standing in for `MEMORY.md.jinja`. That difference is not incidental — it *is*
the harness effect this backend exists to measure.

Reuse rather than reimplement:
- `StrategyManager` (`vendor/balatrollm/src/balatrollm/strategy.py`) under the existing
  `.venv` (which has jinja2) renders `STRATEGY.md` → `--append-system-prompt-file`.
- The spawn/health-poll pattern at `vendor/balatrobot/src/balatrobot/manager.py:55-102`
  (`_wait_for_health()` polls JSON-RPC `health` every 0.5s).

Result rows keep section `J`.

---

## 10. Configuration

Already present in `configs/deployment.json`. Every key must be overridable by an
identically-named CLI flag via the merge in `get_cfg()` (`lmqs.py:96-101`).

```json
"backend": "openai_chat",
"claude_code": {
  "model": "claude-opus-5",
  "auth_route": "subscription",
  "allowed_tools": ["Read", "Edit", "Bash"],
  "permission_mode": "dontAsk",
  "max_turns": 30,
  "wall_clock_timeout_seconds": 900,
  "append_system_prompt": null,
  "append_system_prompt_file": null,
  "use_bare": null,
  "use_safe_mode": true,
  "retain_working_dirs": "on_failure",
  "concurrency_limit": 1,
  "max_budget_usd": null,
  "session_mode": "persistent",
  "session_persistence": true,
  "forward_subagent_text": false
}
```

No hardcoded model. `concurrency_limit` is validated and honored but **pinned to 1 in v1**:
subscription auth shares one rate-limit window across every process, so unbounded
parallelism throttles itself and corrupts the timing data this suite exists to collect.

Record in a comment where the adapter is defined: `claude-opus-5` is $5/$25 per Mtok
(thinking on by default, billed as output); `claude-sonnet-5` is introductory $2/$10
through 2026-08-31, then $3/$15. **The Batch API's 50% discount is unreachable through the
CLI** — it applies only to direct Messages API calls.

---

## 11. UI

Three changes in the existing component structure — no new pages.

1. **Backend preset** (`src/main.jsx:154-163`). The preset row at `main.jsx:156` gains a
   third button beside "Local server" and "OpenRouter". Selecting it sets
   `backend: "claude_code"` and swaps the panel fields — base URL and API key env are
   irrelevant, replaced by model, permission mode, allowed tools, max turns, wall-clock
   timeout, auth route. The `PanelTitle` description ("Connect to an already-running
   OpenAI-compatible server") is wrong for this path and must switch too.
2. **Harness badge** wherever run identity is shown: wizard step 3 review line
   (`main.jsx:189`), run cards (`main.jsx:130`), runs archive (`main.jsx:74-98`), `RunView`
   header (`main.jsx:214-239`). Reuse the `.jbadge` idiom (`styles.css:17`).
3. **Not-comparable callout** when `backend === "claude_code"`, styled like the existing
   `.keywarning` amber block (`styles.css:12`):

   > **Agentic harness run.** These results measure Claude Code *plus* the model — its
   > system prompt, tool definitions, context compaction and subagent machinery — and shift
   > with every CLI release. Compare only against other agentic-harness runs, never against
   > direct-endpoint results for the same model.

Server side: `POST /api/runs` (`server/index.js:287-294`) accepts and validates `backend`;
`startLmqs()` (`:191-221`) **skips `preflightProvider()`** for claude_code — there is no
`/v1/models` to GET — and instead verifies `claude --version` resolves, failing with an
equally clear message. `runState()` (`:94-125`) surfaces `harness`, `harness_version` and
`comparability_class` from the persisted `ui-config.json` so badges render for historical
runs too.

---

## 12. Tests

stdlib `unittest`, matching `scripts/test_lmqs_graders.py` and
`scripts/test_harness_identity.py`. No pytest.

Parser, against `scripts/fixtures/claude_agent/`:
- `clean_run.jsonl` — text, cost, session id, turn count extracted correctly
- `rate_limited.jsonl` — classified `rate_limited` **despite `subtype == "success"`**
- `truncated.jsonl` — classified, does not raise
- `with_subagents.jsonl` — `parent_tool_use_id` call-tree reconstruction
- `unknown_event.jsonl` — preserved raw, skipped by typed layer, does not raise

Plus:
- `ANTHROPIC_API_KEY` absent from the child env dict on the subscription route
- Timeout produces `outcome == "timeout"`, not `crash` — drive through a fake slow
  subprocess so it needs no network
- Section-G prefix stripping yields a `tool_calls` shape `auto_grade()` accepts, with
  `arguments` as a JSON string
- One integration test, skipped unless `LMQS_CLAUDE_INTEGRATION=1`

---

## 13. Remaining commits

1. ~~Identity and bucketing~~ — **done, `b29eba4`**
2. `claude_agent.py`: one-shot mode, stream parser, artifacts, result fields, fixtures,
   unit tests. `lmqs.py` dispatch. Sections A–D, F, I working.
3. Persistent `stream-json` session mode; flip the default to it; `multi_turn` items
   (section D) driven turn-by-turn.
4. UI: backend preset, harness badge, callout, server `backend` plumbing.
5. `claude_mcp_lmqs.py` + section G wiring.
6. `claude_mcp_balatro.py` + `claude_balatro.py` — section J.
7. `docs/CLAUDE_CODE_BACKEND.md` — the user-facing methodology doc.

One-shot must be green before persistent mode starts, but persistent is what ships as the
default, so commit 3 is not optional.

---

## 14. Verification

```bash
# Unit tests — no network
python scripts/test_claude_agent.py
python scripts/test_harness_identity.py
python scripts/test_lmqs_graders.py

# Existing backend unaffected — the critical regression check
python scripts/lmqs.py validate

# Smallest real slice
python scripts/lmqs.py run --stage 1 --backend claude_code --sections A --trials-override 1
```

Confirm on that run:
- rows carry `auth_route`, `claude_cli_version`, `session_id`, `total_cost_usd`, non-null
  `trajectory_path`
- `model_build_id` starts `claude-code-<version>+`; `comparability_class` is
  `agentic_harness` on every row
- `manifest.json` has a `harness` block and `engine.name` is `"claude-code"`
- `raw/agent/*.jsonl` and `raw/trajectories/*.json` exist and correspond
- `agent_cwd/` cleaned on success, retained on failure
- no `ANTHROPIC_API_KEY` in the run dir or in recorded `claude_flags`

```bash
# Bucketing holds end to end
python scripts/lmqs.py run --stage 1 --sections A --trials-override 1   # openai_chat
#  -> the two runs must differ in model_build_id AND comparability_class
#  -> concatenating both results.jsonl and scoring must FAIL the mixing guard

# Section G tool discipline through MCP
python scripts/lmqs.py run --stage 1 --backend claude_code --sections G --trials-override 1
#  -> SIDE_EFFECT_ERROR tag iff send_email was actually called on a non-G4 item

# Timeout path: set wall_clock_timeout_seconds low
#  -> outcome=timeout, harness_failure=true, primary_failure=TIMEOUT, working dir retained

python scripts/lmqs.py score --run-dir runs/<id>
python scripts/claude_balatro.py --seed A7K9M2Q --deck RED --stake WHITE   # last
```

### Known environmental blocker

The subscription account hit its **monthly spend limit** during development, producing
`api_error_status: 429` and `rate_limit_info.status: "rejected"`. The limit was raised, but
if live runs start failing with `terminal_reason: "api_error"`, check
`claude.ai/settings/usage` before debugging the adapter. The captured
`rate_limited.jsonl` fixture is exactly this case.

---

## 15. Out of scope

- No direct Messages API adapter — keep the interface open to one, but do not build it.
- **No automatic retry of failed cases.** Silent retries corrupt cost accounting. Record
  the failure and let the operator decide.
- No web UI or HTTP wrapper. The existing dashboard picks these runs up for free, since
  they land in the same `runs/` layout.
- Never edit `benchmark/lmqs_v1_original/` — `docs/HARNESS_PATCHES.md` establishes that the
  original package is frozen and corrections live only in `scripts/`.
