# AARG Local Model Evaluation

Reproducible execution harness and evidence package for Local Model
Qualification Suite v1.0 (LMQS).

The repository preserves the supplied suite unchanged under
`benchmark/lmqs_v1_original/` and preserves the source ZIP under
`source_package/`. Generated runs are written to `runs/<run-id>/`. Answer keys
are read only by the post-response grader; they are never sent to the target
model.

## Tested endpoint

The default configuration targets the locally served OpenAI-compatible API:

```text
http://127.0.0.1:8080/v1
Qwen3.6-27B-UD-Q4_K_XL.gguf
```

## Commands

Python 3.10+ is sufficient; the harness uses only the standard library.

```powershell
# Package and synthetic-result validation only
python scripts/lmqs.py validate

# Inventory server, hardware, package, and model
python scripts/lmqs.py inventory

# Two untimed warmups
python scripts/lmqs.py warmup --count 2

# Stage 1 non-Balatro evaluation
python scripts/lmqs.py run --stage 1

# Score an existing run
python scripts/lmqs.py score --run-dir runs/<run-id>

# Complete locally supported sequence
python scripts/lmqs.py all --stage 1

# Stage 1 Balatro (after prerequisites are installed)
python scripts/balatro.py prepare
python scripts/balatro.py run --stage 1 --run-dir runs/<run-id>
```

Use `--help` for endpoint, model, seed, timeout, profile, and output options.
Stage 1 is 260 non-Balatro trials and may be lengthy. Interrupted runs resume
without dropping or replacing existing attempts.

## Local dashboard

The browser dashboard configures test groups, launches runs, shows live
progress, exposes reviewer-only grading details, and summarizes Balatro rounds.
It binds only to `127.0.0.1`. Provider secrets are loaded by the backend from
the ignored `.env` file and are never returned to the browser.

```powershell
npm install
npm run dev
# open http://127.0.0.1:4183
```

Active evaluations can be paused between trials, resumed, or stopped while
preserving all evidence already written to the run directory.

## Integrity

- Original benchmark files are not modified.
- Requests contain public prompts only, never `keys/`, rubrics, or expected
  answers.
- Every attempt, including timeout/server/harness failures, is retained.
- Item order and request seeds are saved in `schedule.json`.
- Raw requests, responses, trajectories, telemetry, validation status, and
  structured reviewer rows are retained.
- Automated grading is explicitly marked and does not replace reviewer audit.
- Public-development conclusions are always provisional.
