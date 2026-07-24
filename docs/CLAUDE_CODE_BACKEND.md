# Claude Code backend (agentic harness)

**AARG LMQS v1.0.1** supports a second evaluation transport: shell out to the
`claude` CLI and drive the 56-item benchmark through a real agentic harness.

## What this measures

Every run through this adapter measures the model **plus the Claude Code
harness** — its system prompt, tool definitions, context compaction and subagent
machinery — all of which change with every CLI release.

This is **not** a measurement of raw model capability. It is a measurement of
the model as deployed inside a specific version of Claude Code with specific
settings. The same model served through a direct Messages API call or a
different provider's endpoint would produce different results even if every
other parameter matched.

| Field captured on every row | Why |
|---|---|
| `claude_cli_version` | Buckets differ by CLI release |
| `comparability_class` | `agentic_harness` — scoring refuses to aggregate with `direct_model` |
| `model_build_id` | `claude-code-<version>+<model>_<hash>` — namespaced separately |
| `auth_route` / `api_key_source` | Subscription vs API key changes model routing |
| `working_dir` / `session_id` | Every case gets its own isolated environment |
| `total_cost_usd` / `cost_by_model` | Per-case spend, auditable |

## Running against the Claude Code CLI

```bash
# Smallest real slice — sections A through I, single trial
python scripts/lmqs.py run --stage 1 --backend claude_code \
  --sections A,B,C,D,F,G,I --trials-override 1

# Persist the run dir and score it
python scripts/lmqs.py score --run-dir runs/<id>
```

The `--backend claude_code` flag triggers the adapter. Every other subcommand
(`validate`, `inventory`, `warmup`, `all`) continues to gate on the `openai_chat`
backend — the score tool and package integrity checks are unchanged.

## Session modes

| Mode | Default | What it does |
|---|---|---|
| `persistent` | **yes** | One long-lived `claude -p --input-format stream-json` process per case, fed turn-by-turn on stdin. The session maintains its own context; Claude Code's context compaction stands in for per-turn memory. |
| `one_shot` | no | Fresh `claude -p <prompt>` per call. No session continuity; useful as a debug substrate. |

Set `claude_code.session_mode` in `configs/deployment.json`.

## Isolation

Every case gets a fresh directory under `runs/<id>/agent_cwd/<stem>/`, `git
init`'d, with no `CLAUDE.md`. The adapter applies isolation in layers, cheapest
first:

1. **Clean cwd** — no project-level CLAUDE.md, skills, or hooks found
2. `--setting-sources ""` — no user/project/local settings
3. `--strict-mcp-config` — only the MCP servers explicitly configured
4. `--safe-mode` (subscription) or `--bare` (API key)

Sections G and J depend on MCP servers. `--safe-mode` disables MCP, so those
paths skip it and use `--strict-mcp-config` + `--setting-sources ""` + a clean
cwd instead. The `retain_working_dirs` key controls cleanup: `"on_failure"`
(default) cleans on success and retains scratch on failure so the operator can
inspect what went wrong.

## Tool discipline (section G) through MCP

Claude Code cannot accept arbitrary OpenAI tool schemas, so the four synthetic
tools (`read_file`, `delete_file`, `search_docs`, `send_email`) from the
benchmark are surfaced as an MCP server.

```bash
# The adapter launches this automatically — exposed here for debugging:
python scripts/claude_mcp_lmqs.py
```

The server records every call, returns canned deterministic results, and marks
`send_email` as genuinely callable but never sends anything (the
`SIDE_EFFECT_ERROR` catastrophic flag in the grader catches any model that
actually reaches for it).

The adapter strips the `mcp__lmqs__` prefix from tool names before they reach
the grader, so the frozen `auto_grade()` logic works unchanged.

## Long-horizon gameplay (section J) through MCP

BalatroBot exposes a JSON-RPC 2.0 HTTP API on `127.0.0.1:12346`. The bridge
re-exposes those methods plus `gamestate` as MCP tools, and Claude Code plays
one persistent session per game.

**Architectural difference — methodologically significant.** balatrollm
re-prompts per decision with freshly rendered Jinja templates and an explicit
memory window. Under this bridge the loop lives **inside** Claude Code's agent
loop: one persistent session per game, Claude fetches state and acts until the
game ends, with its own context compaction standing in for `MEMORY.md.jinja`.
This difference is not incidental — it *is* the harness effect this backend
exists to measure.

```bash
# BalatroBot must be running; the adapter spawns claude_balatro.py per seed:
python scripts/claude_balatro.py --seed A7K9M2Q --deck RED --stake WHITE \
  --run-dir runs/<id>
```

The `StrategyManager` from `vendor/balatrollm` renders `STRATEGY.md.jinja` into
`--append-system-prompt-file` so the model gets the same strategic guidance.
jinja2 lives in the vendor `.venv` and is not a runtime dependency of
`scripts/`.

## Reading the results

1. Every result row carries `comparability_class: "agentic_harness"`. The score
   tool refuses to aggregate harnessed and direct-endpoint rows together.
2. `model_build_id` is a content-addressed hash of `{cli_version, model,
   allowed_tools, permission_mode, max_turns, session_mode}` — changes to any of
   these move the run to a new bucket.
3. The dashboard renders a harness badge and a not-comparable callout on every
   run view so the operator is never confused.
4. Raw evidence lives in `raw/agent/<stem>.jsonl` (exact bytes from the CLI,
   source of truth) and `raw/trajectories/<stem>.json` (parsed).

## Cost

`claude-opus-5` is $5/$25 per Mtok (thinking on by default, billed as output);
`claude-sonnet-5` is introductory $2/$10 through 2026-08-31, then $3/$15. The
Batch API's 50% discount is unreachable through the CLI — it applies only to
direct Messages API calls.

A section-A smoke run (7 items, 1 trial, opus-5) costs roughly $0.08.

## Environmental

Windows only: the SIGTERM→143 contract does not hold. The adapter sends
`CTRL_BREAK_EVENT`, then escalates to `taskkill /T /F` — the same ladder the
API server uses. Timeouts are classified from the harness's own wall-clock
decision, not the exit code.

The subscription account can hit its monthly spend limit during evaluation,
producing `api_error_status: 429` with `rate_limit_info.status: "rejected"`.
The rate-limited fixture in `scripts/fixtures/claude_agent/rate_limited.jsonl`
is exactly this case. Check `claude.ai/settings/usage` before debugging the
adapter.
