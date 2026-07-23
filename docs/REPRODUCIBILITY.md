# Reproducibility

Run commands from the repository root. Each run is immutable by default. If an
execution is interrupted, repeat the same command with `--run-dir` pointing to
the existing directory; completed schedule entries are skipped and retained.

The target model sees only `messages`, the synthetic Section G tool schemas,
and deterministic tool results where applicable. It receives no benchmark key,
rubric, reviewer note, or grader implementation.

## Required sequences

```powershell
python scripts/lmqs.py validate
python scripts/lmqs.py run --stage 1
python scripts/balatro.py run --stage 1 --run-dir runs/<run-id>
python scripts/lmqs.py score --run-dir runs/<run-id>
python scripts/lmqs.py all --stage 1
```

For an exact rerun, use the saved `manifest.json`, `schedule.json`, and
`COMMANDS.log`. Profile changes require a new run ID.

Balatro installation is deliberately separate because it requires externally
installed game components. `scripts/balatro.py prepare` clones and records the
official repositories but does not invent or automate undocumented game
installation steps.

