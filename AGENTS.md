# AGENTS.md

Guidance for coding agents working in this repository.

## What this is

**AARG LMQS** (Local Model Qualification Suite) — an evaluation harness that scores models
against a fixed 56-item benchmark plus a long-horizon Balatro gameplay section.

## Active work

| Brief | Status |
|---|---|
| [Claude Code subprocess backend](docs/CLAUDE_CODE_BACKEND_IMPLEMENTATION.md) | In progress on branch `claude-code-backend`. Commit 1 of 7 landed. **Read the brief end to end before touching this work** — it documents CLI behaviour and real `stream-json` event shapes that contradict the official docs. |

## Layout

| Path | Runtime | Purpose |
|---|---|---|
| `scripts/lmqs.py` | Python 3, **stdlib only** | The evaluation runner. Subcommands: `validate`, `inventory`, `warmup`, `run`, `score`, `all` |
| `server/index.js` | Node 20, ESM, zero deps | HTTP API on `127.0.0.1:4184`. Loopback-only by design |
| `src/main.jsx` | React 19 + Vite | Dashboard on `127.0.0.1:4183`, proxies `/api` → 4184 |
| `benchmark/lmqs_v1_original/` | — | **FROZEN. Never edit.** |
| `vendor/` | Python, own `.venv` | `balatrollm` + `balatrobot` submodules |
| `runs/`, `logs/` | — | Generated evidence, gitignored |

## Rules

1. **`benchmark/lmqs_v1_original/` is never modified.** `docs/HARNESS_PATCHES.md`
   establishes that the original package is frozen and corrections live only in `scripts/`.
   The supplied `tools/score_results.py` stays authoritative and is invoked unchanged.
2. **`scripts/` is stdlib-only.** No pip installs, no third-party imports. The Node server
   has zero runtime dependencies too. Keep it that way — vendored code has its own `.venv`.
3. **Runs are immutable.** Re-run with `--run-dir` against an existing dir to resume;
   completed schedule entries are skipped. Profile changes require a new run ID.
4. **Never fabricate results.** Harness and transport failures are emitted as schema-valid
   rows with `harness_failure: true` — never discarded, never blamed on the model.
   `scripts/balatro.py` deliberately refuses to invent Balatro outcomes and raises instead.
5. **Never mix comparability classes.** A harnessed run measures model *plus* harness and
   may only be compared against other harnessed runs. `check_comparability()` in
   `scripts/lmqs.py` enforces this at score time; do not weaken it.
6. Secrets live in `.env` (gitignored) and are referenced by *environment variable name*
   via `api_key_env` / `apiKeyEnv`. Never write a key into config, code, or a run dir.

## Commands

```bash
# Python tests (stdlib unittest — there is no pytest here)
python scripts/test_lmqs_graders.py
python scripts/test_harness_identity.py

# Package integrity: hashes, JSONL, IDs, key recomputation, scorer smoke
python scripts/lmqs.py validate

# Node tests
npm test

# Dashboard + API together
npm run dev

# A minimal evaluation run
python scripts/lmqs.py run --stage 1 --sections A --trials-override 1
```

## Conventions

- `scripts/lmqs.py` is written in a deliberately dense style — compact one-line functions,
  minimal comments. Match it. Comments there explain *why*, not *what*.
- Result rows must satisfy `validate_result()` (`scripts/lmqs.py`). The schema at
  `benchmark/lmqs_v1_original/schemas/result.schema.json` sets `additionalProperties: true`,
  so new fields are additive and need no migration — but `primary_failure` is a **closed
  enum** and must not be extended.
- Sections are single letters `A`–`K`. `E` is disabled (`DISABLED_SECTIONS`); `J` is
  Balatro. `H` and `K` are unused.
