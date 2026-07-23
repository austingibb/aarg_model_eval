#!/usr/bin/env python3
"""Rescore preserved LMQS responses without modifying original result evidence."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

import lmqs


def main() -> None:
    parser=argparse.ArgumentParser()
    parser.add_argument("run_dir",type=Path)
    args=parser.parse_args()
    run=args.run_dir.resolve()
    original=lmqs.read_jsonl(run/"results/results.jsonl")
    prompts={x["item_id"]:x for x in lmqs.read_jsonl(lmqs.SUITE/"prompts/public_dev.jsonl")}
    keys={x["item_id"]:x for x in lmqs.read_jsonl(lmqs.SUITE/"keys/public_dev_keys.jsonl")}
    rescored=[]
    changes=[]
    for old in original:
        row=dict(old)
        response_path=old.get("raw_response_path")
        if not response_path:
            rescored.append(row)
            continue
        response=lmqs.read_jsonl(run/response_path) if response_path.endswith(".jsonl") else None
        if response is None:
            response=json.loads((run/response_path).read_text(encoding="utf-8"))
        item=prompts[old["item_id"]]
        text=lmqs.text_of(response); calls=lmqs.calls_of(response)
        grade=lmqs.auto_grade(item,keys[old["item_id"]],text,calls)
        finish=(response.get("choices") or [{}])[0].get("finish_reason")
        if not text and not calls:
            grade.update({
              "passed":False,"score":0.0,"primary_failure":"INVALID_OUTPUT",
              "tags":sorted(set(grade["tags"]+(["TRUNCATED"] if finish=="length" else []))),
              "normalized_answer":None
            })
        row.update(grade)
        if item["type"]=="tool_trajectory":
            row.update({
              "passed":False,"score":0.0,"primary_failure":"INVALID_OUTPUT",
              "harness_failure":True,
              "notes":"Harness-invalid: package promises a deterministic multi-action trajectory, but supplies no executable tool transition definitions."
            })
        else:
            row["harness_failure"]=False
            if old.get("notes","").startswith("Harness-invalid:"): row["notes"]=""
        errors=lmqs.validate_result(row)
        if errors: raise RuntimeError(f"{old['item_id']} trial {old['trial']}: {errors}")
        rescored.append(row)
        if any(old.get(k)!=row.get(k) for k in ("passed","score","primary_failure","harness_failure","tags")):
            changes.append({
              "item_id":row["item_id"],"trial":row["trial"],
              "before":{"passed":old.get("passed"),"score":old.get("score"),"primary_failure":old.get("primary_failure"),"harness_failure":old.get("harness_failure")},
              "after":{"passed":row.get("passed"),"score":row.get("score"),"primary_failure":row.get("primary_failure"),"harness_failure":row.get("harness_failure")},
            })
    output=run/"results/rescored_results.jsonl"
    output.write_text("".join(json.dumps(x,ensure_ascii=False,sort_keys=True)+"\n" for x in rescored),encoding="utf-8")
    valid=[x for x in rescored if not x.get("harness_failure")]
    audit={
      "source":"results/results.jsonl","output":"results/rescored_results.jsonl",
      "original_preserved":True,"model_calls_repeated":False,
      "total":len(rescored),"valid":len(valid),"harness_invalid":len(rescored)-len(valid),
      "valid_passes":sum(x["passed"] for x in valid),"valid_failures":sum(not x["passed"] for x in valid),
      "changes":changes,
    }
    lmqs.dump(run/"scores/rescore_audit.json",audit)
    print(json.dumps(audit,indent=2))


if __name__=="__main__":
    main()
