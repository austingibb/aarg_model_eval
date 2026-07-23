#!/usr/bin/env python3
"""Pinned Balatro preparation and explicit blocker/resumption helper."""
import argparse, datetime as dt, hashlib, json, subprocess
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
URLS={"balatrollm":"https://github.com/coder/balatrollm","balatrobench":"https://github.com/coder/balatrobench"}

def git(*args,cwd=None): return subprocess.run(["git",*args],cwd=cwd,check=True,text=True,capture_output=True)
def prepare():
    ext=ROOT/"external"; ext.mkdir(exist_ok=True)
    revisions={}
    for name,url in URLS.items():
        dst=ext/name
        if not dst.exists(): git("clone",url,str(dst))
        revisions[name]=git("rev-parse","HEAD",cwd=dst).stdout.strip()
    print(json.dumps(revisions,indent=2))
    print("Read external/balatrollm installation instructions before installing game components.")
def run(args):
    run=args.run_dir.resolve(); (run/"balatro").mkdir(parents=True,exist_ok=True)
    blocker=run/"BLOCKERS.md"
    blocker.write_text("""# Blockers

## Balatro

Balatro execution was not started automatically. The official BalatroLLM
installation requires a locally installed Balatro/BalatroBot game environment;
no path or verified version was discoverable. No results were fabricated.

Resume after following the pinned repository's current instructions:

```powershell
python scripts/balatro.py prepare
# install/configure Balatro and BalatroBot per external/balatrollm documentation
python scripts/balatro.py run --stage 1 --run-dir """+str(run)+"""
```
""",encoding="utf-8")
    raise SystemExit("Balatro prerequisites unresolved; blocker recorded.")
def main():
    p=argparse.ArgumentParser(); s=p.add_subparsers(dest="cmd",required=True)
    s.add_parser("prepare"); r=s.add_parser("run"); r.add_argument("--stage",type=int,default=1); r.add_argument("--run-dir",type=Path,required=True)
    a=p.parse_args(); prepare() if a.cmd=="prepare" else run(a)
if __name__=="__main__": main()
