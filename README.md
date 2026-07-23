# AARG Local Model Qualification Suite

AARG Local Model Qualification Suite (LMQS) is a reproducible evaluation
harness for deciding whether a deployed language model is suitable for primary
agent work, subagent work, or neither role. It evaluates the complete served
system—not just the model checkpoint—and preserves the evidence needed to audit
every result.

The suite combines short-form reasoning and agent-behavior tests with Balatro
gameplay as a long-horizon planning test. The included browser dashboard can
configure runs, monitor progress, inspect individual trials, review raw model
responses, and reopen completed runs.

> The included `public_dev` set is a development benchmark. Results from it are
> provisional and should not be presented as uncontaminated private
> qualification results.

## Suite version

The preserved original benchmark is **LMQS v1.0**. The current runnable suite
release is **LMQS v1.0.1**, consisting of the unchanged v1.0 benchmark plus the
documented compatible harness and grader patches in this repository. The
canonical release number is stored in [`SUITE_VERSION`](SUITE_VERSION).

LMQS uses semantic versioning for the benchmark and its scoring behavior:

| Version | Meaning |
| --- | --- |
| **v1.0** | The original suite: prompts, keys, rubrics, trial schedules, role gates, and scoring definitions. |
| **v1.0.1** | Compatible patches to v1.0. These may repair defects in validation, orchestration, parsing, or grading, but do not intentionally add tests or change benchmark intent. Original files and patch evidence must remain available. This is the current release line. |
| **v1.1** | Adds tests or compatible measurements while retaining the v1.0 tests and meaning. A v1.1 implementation can still report a comparable v1.0 subset. |
| **v2.0** | A new evaluation generation. It may remove or replace prior tests, use a leaner test set, revise the harness, or change scoring and qualification design. It is not guaranteed to be a strict superset of v1.x and its aggregate results are not directly comparable by default. |

The suite version is separate from the dashboard or runner implementation
version. Any result report should identify both the benchmark version and the
exact harness revision. Patch releases must never silently rewrite historical
evidence or convert an original failed attempt into a successful attempt.

## What it evaluates

The non-Balatro development set contains 56 items grouped by capability:

| Group | Capability | What it checks |
| --- | --- | --- |
| A | Rule reasoning | Ordered rules, constraints, optimization, and exact arithmetic |
| B | Practical goal inference | Whether the model identifies the useful and safe real-world action behind an underspecified request |
| C | Representation invariance | Whether equivalent wording and representations produce the same correct conclusion |
| D | Multi-turn state tracking | Whether facts and changes remain correct across a continuing conversation |
| E | Error recovery | Recovery after failed tools or actions; currently disabled while its trajectory evaluation is repaired |
| F | Exact constraints and formats | JSON schemas, output limits, coding constraints, and other strict instructions |
| G | Tool discipline | Correct tool selection, legal arguments, and avoidance of fabricated or premature success |
| I | Closed-corpus calibration | Whether the model answers only from supplied evidence and abstains when the answer is absent |
| J | Balatro qualification | Long-horizon planning, adaptation, legal action selection, and resource management across complete games |

Deterministic items use executable or exact validators wherever possible.
Rubric-based items expose explicit reviewer fields and preserve the response for
human review. A consistent wrong answer remains wrong, and a model-judge opinion
cannot override an executable validator failure.

Balatro is a first-class part of the index, not a bonus benchmark. Game progress
is expressed as rounds reached rather than antes, and reports aggregate attempts
within each seed before comparing performance across unique seeds.

## Integrity model

- The supplied ZIP is preserved under `source_package/`.
- Its extracted original is preserved under `benchmark/lmqs_v1_original/`.
- Original prompts, answer keys, rubrics, thresholds, and expected answers are
  not edited to improve a model's score.
- Necessary harness repairs are implemented separately and documented in
  [`docs/HARNESS_PATCHES.md`](docs/HARNESS_PATCHES.md).
- Answer keys are loaded only by the local grader. They are never included in
  model messages, tool-visible files, retrieval context, or the model sandbox.
- Every attempt is retained, including malformed responses, timeouts, provider
  errors, incomplete trials, and harness failures.
- Model failures and harness/provider failures are recorded separately.
- Randomized schedules and RNG seeds are saved for repeatable comparisons.
- Raw requests, responses, tool trajectories, timing, telemetry, and reviewer
  records are preserved in the run directory.
- Generated evidence is ignored by Git by default because it can be large and
  may contain sensitive prompt or provider data.

## Requirements

- Windows PowerShell (the runner's hardware inventory currently uses Windows
  commands)
- Python 3.10 or newer
- Node.js 20 or newer and npm
- An OpenAI-compatible chat-completions endpoint, either local or hosted
- Optional: NVIDIA tooling for GPU telemetry
- Optional for group J: Balatro, BalatroBot, and the pinned BalatroLLM setup

The core Python runner uses only the standard library. The dashboard is React
and Vite and binds to loopback addresses only.

## Quick start

Install the dashboard dependencies:

```powershell
npm install
```

Create a local environment file when a provider requires authentication:

```powershell
Copy-Item .env.example .env
```

Then set only the key you need:

```dotenv
OPENROUTER_API_KEY=
LMQS_API_KEY=
```

`.env` and `.env.*` are ignored by Git. Provider keys are read by the backend
and are not returned to the browser.

Start the dashboard:

```powershell
npm run dev
```

Open <http://127.0.0.1:4183>. The API server listens on
`http://127.0.0.1:4184`; Vite proxies browser API requests to it.

From **Start test**, select any combination of groups A–I and group J. Balatro
may run by itself. Enter the exact endpoint and model identifier used by the
server; for OpenRouter this is the provider model slug. Do not substitute a
display name for the served model identifier.

## Command-line runner

The default deployment profile is stored in
[`configs/deployment.json`](configs/deployment.json). Override its values with
CLI flags rather than editing benchmark content.

```powershell
# Verify package hashes, JSONL, IDs, answer keys, schema, and scorer
python scripts/lmqs.py validate

# Record server, model file, OS, CPU, RAM, and GPU information
python scripts/lmqs.py inventory

# Perform the required untimed warmups
python scripts/lmqs.py warmup --count 2

# Run Stage 1 against the configured endpoint
python scripts/lmqs.py run --stage 1

# Run selected groups only
python scripts/lmqs.py run --stage 1 --sections A,B,C

# Run one trial per selected item
python scripts/lmqs.py run --stage 1 --trials-override 1

# Score an existing run
python scripts/lmqs.py score --run-dir runs/<run-id>

# Validate, warm up, and run the selected stage
python scripts/lmqs.py all --stage 1
```

Common endpoint overrides:

```powershell
python scripts/lmqs.py run `
  --stage 1 `
  --base-url http://127.0.0.1:8080/v1 `
  --model exact-served-model-id `
  --api-key-env LMQS_API_KEY `
  --max-tokens 16384 `
  --timeout-seconds 180
```

Run `python scripts/lmqs.py <command> --help` for sampling, model-path,
thinking, schedule-seed, section, and profile options.

Stage 1 normally executes five trials per single-turn item and three trials per
expensive multi-turn episode. It is intended to reveal broken integrations and
obvious disqualifiers, not support close ranking claims. Stage 2 uses the
qualification trial schedule and should run only after Stage 1 demonstrates
that the harness and deployed system are stable.

## Balatro qualification

The dashboard integrates Balatro as group J and displays:

- planned and completed games;
- current game and round;
- cash, current score, required score, and game state;
- wins;
- average, median, 25th-percentile, and 75th-percentile rounds reached.

BalatroLLM acts as the agent harness. It starts BalatroBot-controlled game
instances, sends the current game state and available actions to the configured
OpenAI-compatible model, executes returned actions, and records requests,
responses, game states, screenshots, statistics, and logs.

Prepare the pinned external repositories with:

```powershell
python scripts/balatro.py prepare
```

Follow the checked-out BalatroLLM repository's current installation
instructions rather than relying on stale commands. The evaluation must record
the exact BalatroLLM, BalatroBot, BalatroBench, game, strategy, deck, stake,
seed, and model configuration. Missing game prerequisites are reported as a
blocker; the harness does not fabricate results.

## Run evidence

Each run is written beneath `runs/<run-id>/` and is available through the
**Runs** archive in the dashboard. A complete qualification evidence package is
expected to contain:

```text
RUN_REPORT.md
EXECUTIVE_SUMMARY.md
BLOCKERS.md
PATCHES.md
COMMANDS.log
ENVIRONMENT.txt
manifest.yaml
package_hashes.txt
git_revisions.txt
raw/
results/
scores/
balatro/
patches/
logs/
```

The dashboard's trial drawer links the human-readable test description, grading
method, observable model response, and structured result. A stop request first
asks the worker to exit cleanly, then force-terminates the evaluation and its
Balatro child process if it does not stop within ten seconds. Preserved trials
remain visible and the run is marked `TERMINATED`.

## Rescoring patched runs

Compatible grader patches can be applied to existing evidence without changing
the raw response:

```powershell
python scripts/rescore_run.py runs/<run-id>
```

This creates `results/rescored_results.jsonl` and
`scores/rescore_audit.json`. It does not overwrite the original
`results/results.jsonl`. Review the audit file and harness patch documentation
before comparing original and rescored totals.

## Development

```powershell
# Python grader tests
python -m unittest scripts.test_lmqs_graders

# Dashboard/API tests
npm test

# Production build
npm run build
```

Additional documentation:

- [`docs/REPRODUCIBILITY.md`](docs/REPRODUCIBILITY.md)
- [`docs/SCORING.md`](docs/SCORING.md)
- [`docs/HARNESS_PATCHES.md`](docs/HARNESS_PATCHES.md)

## Interpreting results

Report sections separately with raw counts, pass rates, uncertainty intervals,
failure tags, catastrophic flags, and invalid/harness-failed counts. Do not hide
a weak capability behind one universal average. For repeated paraphrases, use
the underlying problem as the uncertainty unit; for Balatro, aggregate attempts
within a seed and estimate uncertainty across unique seeds.

Qualification applies only to the exact tested deployed system: checkpoint and
revision, quantization and file hash, chat template, inference engine and
commit, tool parser, sampling profile, context and KV-cache configuration,
hardware placement, offloading, and Balatro strategy revisions. It must not be
generalized to an untested quantization or serving configuration.

Final role assignment remains a human review decision. The suite supplies
reproducible evidence; it does not self-authorize a model for production use.
