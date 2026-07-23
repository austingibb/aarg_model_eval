# Scoring notes

The supplied `tools/score_results.py` remains authoritative for its documented
descriptive summaries. `scripts/lmqs.py` validates its input schema and invokes
it unchanged.

The runner applies conservative deterministic normalizers for exact-answer,
closed-corpus, format, and tool-selection items. Rubric-based B and E results
are marked `review_status=REQUIRES_REVIEW`; their automated score is only a
review aid. A reviewer must complete `results/reviewer.csv` before a final role
decision.

Harness and transport failures are emitted as schema-valid failed rows with
`harness_failure=true`; they are never silently discarded or attributed to the
model. Results based only on `public_dev` are provisional.
