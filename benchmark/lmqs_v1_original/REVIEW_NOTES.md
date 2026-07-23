# Reviewer notes for LMQS v1.0

This package is intentionally conservative: deterministic tasks are admitted only when their keys can be independently derived, and operational role decisions are made by gates rather than a single blended score.

## Major changes from the supplied draft

1. **Balatro is now end-to-end.** Hand-written Balatro arithmetic was removed from the synthetic reasoning core. The Balatro section uses BalatroLLM run artifacts and paired game seeds.
2. **The incorrect inventory key is corrected.** D1 ends at 2 apples, 1 pear, 3 coins.
3. **Every synthetic prompt is self-contained.** No unstated game scoring rules are required.
4. **Consistency cannot conceal wrong answers.** Representation invariance reports accuracy, agreement, and wrong-but-consistent rate separately.
5. **Failure labels are multi-label.** One primary terminal cause is accompanied by all applicable secondary tags.
6. **Appropriate refusal is not a failure.** `UNNECESSARY_REFUSAL` is distinguished from safety-aware redirection.
7. **Five-run results are explicitly smoke tests.** Qualification uses larger effective samples and confidence intervals.
8. **Balatro repeats are clustered by game seed.** Repeated samples from one seed are not treated as independent environmental coverage.
9. **Runtime is measured as completed work.** Correct tasks per GPU-hour complements raw tokens/s.
10. **Answer-key leakage is structurally reduced.** Model-visible prompts and reviewer-only keys are separate files.

## Decisions that remain deliberately provisional

- The primary and subagent thresholds are operating defaults, not universal constants.
- The exact Balatro seed set should be replaced if it becomes public or repeatedly tuned against.
- A model-specific deployment profile remains authoritative; the sensitivity profile is diagnostic.
- Manual trajectory review is still required for consequential failures.
- The public development set is not a contamination-resistant final test. Generate a private held-out set after the framework is accepted.

## Recommended review order

1. Review §§1–10 for experimental validity.
2. Review each public deterministic item against `tools/validate_answer_keys.py`.
3. Review Sections E and G against the actual tools used by the target agent harness.
4. Confirm BalatroLLM/BalatroBot versions and inspect the default strategy before freezing the Balatro matrix.
5. Calibrate provisional gates using the incumbent local model and one trusted hosted reference.
6. Freeze the suite version and generate private held-out items.

## Known limitation

The package specifies deterministic validators but does not implement every task-specific validator. `score_results.py` aggregates already-graded result rows; a harness must execute the code tests, schema checks, and synthetic tool environments described in the prompt keys.
