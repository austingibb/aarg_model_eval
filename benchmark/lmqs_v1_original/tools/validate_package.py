#!/usr/bin/env python3
from __future__ import annotations

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()

prompts = [json.loads(x) for x in (ROOT / "prompts/public_dev.jsonl").read_text(encoding="utf-8").splitlines() if x]
keys = [json.loads(x) for x in (ROOT / "keys/public_dev_keys.jsonl").read_text(encoding="utf-8").splitlines() if x]
assert len(prompts) == len(keys) == 56
pids = [x["item_id"] for x in prompts]
kids = [x["item_id"] for x in keys]
assert len(pids) == len(set(pids))
assert set(pids) == set(kids)
assert all("gold" not in p for p in prompts)
assert all("rubric" not in p for p in prompts)
print("Package validation passed")
for rel in ["README.md", "prompts/public_dev.jsonl", "keys/public_dev_keys.jsonl", "configs/balatro_eval.yaml", "schemas/result.schema.json"]:
    path = ROOT / rel
    print(f"{sha(path)}  {rel}")
