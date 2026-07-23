#!/usr/bin/env python3
"""One-time, auditable correction for pre-fix empty length-limited rows."""
import json, shutil, sys
from pathlib import Path

run=Path(sys.argv[1]).resolve()
results=run/"results/results.jsonl"
backup=run/"results/results.before_truncation_reclassification.jsonl"
if not backup.exists(): shutil.copy2(results,backup)
rows=[]
for line in results.read_text(encoding="utf-8").splitlines():
    row=json.loads(line)
    response=json.loads((run/row["raw_response_path"]).read_text(encoding="utf-8"))
    choice=(response.get("choices") or [{}])[0]
    message=choice.get("message") or {}
    if choice.get("finish_reason")=="length" and not message.get("content") and not message.get("tool_calls"):
        row["primary_failure"]="INVALID_OUTPUT"
        row["passed"]=False; row["score"]=0.0; row["normalized_answer"]=None
        row["tags"]=sorted(set(row.get("tags",[])+["TRUNCATED"]))
        row["notes"]="Reclassified from WRONG: token cap exhausted in reasoning_content; observable content empty."
    rows.append(row)
results.write_text("".join(json.dumps(r,sort_keys=True)+"\n" for r in rows),encoding="utf-8")
print(f"reclassified {len(rows)} rows; original preserved at {backup}")
