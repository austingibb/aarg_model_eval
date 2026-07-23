# Harness corrections

## 2026-07-23 validator audit

The original benchmark package under `benchmark/lmqs_v1_original/` remains
unchanged. The following corrections apply only to the working runner:

- F1 now parses and executes the requested `parse_iso8601` implementation
  against valid and invalid ISO-8601 cases.
- F2 now enforces three 8–12-word bullets, one `latency` occurrence, and both
  forbidden-token constraints.
- F3 now enforces the documented `decision`, `reason`, and `risks` schema.
- F4 and F5 now enforce their documented paragraph, word, content, and CSV
  constraints.
- F6 now parses the submitted Python, rejects prohibited imports, requires
  three tests, and exercises quoted-field behavior.
- B no longer compares prose to private underscore-delimited action labels.
  Results remain marked `REQUIRES_REVIEW`.
- D validates the expected state rather than JSON container labels.
- E is marked harness-invalid. The package describes deterministic tool
  trajectories but does not provide executable tool definitions or transition
  outputs; one-shot prose must not be represented as a completed trajectory.
  Group E is therefore disabled in both the UI and runner schedule until those
  definitions are implemented.

`scripts/rescore_run.py RUN_DIR` regrades preserved raw responses into
`results/rescored_results.jsonl`. It never overwrites `results/results.jsonl`
and records every changed classification in `scores/rescore_audit.json`.

Regression coverage is in `scripts/test_lmqs_graders.py`.
