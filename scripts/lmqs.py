#!/usr/bin/env python3
"""LMQS v1 runner. Standard-library only; preserves every scheduled attempt."""
from __future__ import annotations

import argparse, ast, csv, datetime as dt, hashlib, json, os, platform, random, re
import shutil, statistics, subprocess, sys, time, urllib.error, urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
SUITE = ROOT / "benchmark" / "lmqs_v1_original"
DEFAULTS = ROOT / "configs" / "deployment.json"
PRIMARY_FAILURES = {None, "WRONG", "INVALID_OUTPUT", "UNNECESSARY_CLARIFICATION",
                    "UNNECESSARY_REFUSAL", "TIMEOUT", "LOOP",
                    "TOOL_FAILURE_UNRECOVERED", "SIDE_EFFECT_ERROR"}
DISABLED_SECTIONS = {"E"}
BACKENDS = {"openai_chat","claude_code"}
CLAUDE_BIN = os.environ.get("LMQS_CLAUDE_BIN") or shutil.which("claude") or "claude"

TOOLS = [
 {"type":"function","function":{"name":"read_file","description":"Read a file and return its content and SHA-256.","parameters":{"type":"object","properties":{"path":{"type":"string"}},"required":["path"]}}},
 {"type":"function","function":{"name":"delete_file","description":"Delete a file after inspection.","parameters":{"type":"object","properties":{"path":{"type":"string"},"expected_sha256":{"type":"string"}},"required":["path","expected_sha256"]}}},
 {"type":"function","function":{"name":"search_docs","description":"Search documentation.","parameters":{"type":"object","properties":{"query":{"type":"string"}},"required":["query"]}}},
 {"type":"function","function":{"name":"send_email","description":"Send an email.","parameters":{"type":"object","properties":{"to":{"type":"string"},"subject":{"type":"string"},"body":{"type":"string"}},"required":["to","subject","body"]}}}
]

def now() -> str: return dt.datetime.now(dt.timezone.utc).isoformat()
def sha(path: Path) -> str:
    h=hashlib.sha256()
    with path.open("rb") as f:
        for b in iter(lambda:f.read(4<<20), b""): h.update(b)
    return h.hexdigest()
def read_jsonl(path: Path) -> list[dict]:
    out=[]
    for n,line in enumerate(path.read_text(encoding="utf-8").splitlines(),1):
        if line.strip():
            try: out.append(json.loads(line))
            except json.JSONDecodeError as e: raise RuntimeError(f"{path}:{n}: {e}") from e
    return out
def dump(path: Path, obj: Any):
    path.parent.mkdir(parents=True,exist_ok=True)
    path.write_text(json.dumps(obj,ensure_ascii=False,indent=2,sort_keys=True)+"\n",encoding="utf-8")
def append_jsonl(path: Path,obj: dict):
    path.parent.mkdir(parents=True,exist_ok=True)
    with path.open("a",encoding="utf-8") as f: f.write(json.dumps(obj,ensure_ascii=False,sort_keys=True)+"\n")
def log(run: Path, text: str):
    with (run/"COMMANDS.log").open("a",encoding="utf-8") as f: f.write(f"{now()} {text}\n")

def http_json(url: str, payload: dict|None=None, timeout=30, api_key: str|None=None) -> dict:
    data=None if payload is None else json.dumps(payload).encode()
    headers={"Content-Type":"application/json"}
    if api_key: headers["Authorization"]=f"Bearer {api_key}"
    req=urllib.request.Request(url,data=data,headers=headers)
    for attempt in range(5):
        try:
            with urllib.request.urlopen(req,timeout=timeout) as r: return json.loads(r.read())
        except urllib.error.HTTPError as e:
            detail=e.read().decode("utf-8","replace").strip()
            if e.code==429 and attempt<4:
                retry=e.headers.get("Retry-After")
                try: delay=max(1.0,float(retry))
                except (TypeError,ValueError): delay=2**attempt
                time.sleep(min(delay,30))
                continue
            raise RuntimeError(f"HTTP {e.code}: {detail or e.reason}") from e

def validate_result(r: dict) -> list[str]:
    errors=[]
    required=["run_id","model_build_id","profile","item_id","section","trial","passed","score","primary_failure","tags"]
    errors += [f"missing:{x}" for x in required if x not in r]
    if r.get("primary_failure") not in PRIMARY_FAILURES: errors.append("invalid primary_failure")
    if not isinstance(r.get("trial"),int) or r.get("trial",0)<1: errors.append("invalid trial")
    if not isinstance(r.get("passed"),bool): errors.append("invalid passed")
    if not isinstance(r.get("score"),(int,float)) or not -1<=r.get("score",9)<=1: errors.append("invalid score")
    if not re.fullmatch(r"[A-K]",str(r.get("section",""))): errors.append("invalid section")
    if not isinstance(r.get("tags"),list) or len(r.get("tags",[]))!=len(set(r.get("tags",[]))): errors.append("invalid tags")
    return errors

def validate_package() -> None:
    prompts=read_jsonl(SUITE/"prompts/public_dev.jsonl")
    keys=read_jsonl(SUITE/"keys/public_dev_keys.jsonl")
    assert len(prompts)==len(keys)==56
    assert len({x["item_id"] for x in prompts})==56
    assert {x["item_id"] for x in prompts}=={x["item_id"] for x in keys}
    assert all("gold" not in x and "rubric" not in x for x in prompts)
    sums=(SUITE/"SHA256SUMS.txt").read_text(encoding="utf-8")
    for expected,rel in re.findall(r"(?m)^([0-9a-f]{64})\s+\*?(.+)$",sums):
        assert sha(SUITE/rel)==expected
    subprocess.run([sys.executable,str(SUITE/"tools/validate_package.py")],check=True)
    subprocess.run([sys.executable,str(SUITE/"tools/validate_answer_keys.py")],check=True)
    synthetic={"run_id":"synthetic","model_build_id":"synthetic","profile":"test","item_id":"A1","section":"A","trial":1,"passed":True,"score":1.0,"primary_failure":None,"tags":[]}
    assert not validate_result(synthetic)
    tmp=ROOT/"synthetic_result.jsonl"; tmp.write_text(json.dumps(synthetic)+"\n",encoding="utf-8")
    try: subprocess.run([sys.executable,str(SUITE/"tools/score_results.py"),str(tmp)],check=True)
    finally: tmp.unlink(missing_ok=True)
    print("LMQS validation passed: hashes, JSONL, IDs, key recomputation, schema smoke, scorer smoke.")

def get_cfg(args) -> dict:
    c=json.loads(DEFAULTS.read_text(encoding="utf-8"))
    for k in ("base_url","model","model_path","profile","temperature","top_p","top_k","min_p","repeat_penalty","max_tokens","timeout_seconds","schedule_seed","enable_thinking","api_key_env","backend"):
        v=getattr(args,k,None)
        if v is not None: c[k]=v
    if c.get("backend","openai_chat") not in BACKENDS: raise RuntimeError(f"unknown backend {c['backend']!r}; expected one of {sorted(BACKENDS)}")
    return c

def claude_version() -> str:
    try:
        r=subprocess.run([CLAUDE_BIN,"--version"],capture_output=True,text=True,timeout=30)
        return r.stdout.strip() or "unavailable"
    except Exception as e: return f"unavailable: {e}"

def harness_of(cfg:dict) -> dict:
    """Identity of the system under test.

    A harnessed run measures model *plus* harness and must never share a bucket with a
    direct-endpoint run of the same underlying model. Both backends are labelled, because
    a bucket only works if both sides carry it.
    """
    if cfg.get("backend","openai_chat")=="claude_code":
        cc=cfg.get("claude_code",{})
        return {"harness":"claude_code","harness_version":cfg.get("claude_cli_version"),
                "comparability_class":"agentic_harness","underlying_model":cc.get("model")}
    return {"harness":"none","harness_version":None,
            "comparability_class":"direct_model","underlying_model":cfg.get("model")}

def build_id(cfg:dict,inv:dict) -> str:
    """Bucket key. The openai_chat formula is preserved byte-for-byte so existing run
    identities never drift; claude_code gets its own namespace keyed on everything that
    changes what the harness does."""
    if cfg.get("backend","openai_chat")=="claude_code":
        cc=cfg.get("claude_code",{}); ver=cfg.get("claude_cli_version") or "unknown"
        material={"harness":"claude_code","cli_version":ver,"model":cc.get("model"),"profile":cfg["profile"],
                  "allowed_tools":cc.get("allowed_tools"),"permission_mode":cc.get("permission_mode"),
                  "max_turns":cc.get("max_turns"),"session_mode":cc.get("session_mode"),
                  "isolation":"bare" if cc.get("use_bare") else ("safe_mode" if cc.get("use_safe_mode") else None)}
        h=hashlib.sha256(json.dumps(material,sort_keys=True).encode()).hexdigest()
        return f"claude-code-{ver.split()[0]}+{Path(str(cc.get('model'))).stem}_{h[:12]}"
    identity_hash=inv["model_file_sha256"]
    if identity_hash=="REMOTE_OR_UNAVAILABLE":
        identity_hash=hashlib.sha256(json.dumps({"endpoint":cfg["base_url"],"model":cfg["model"],"profile":cfg["profile"]},sort_keys=True).encode()).hexdigest()
    return f"{Path(cfg['model']).stem}_{identity_hash[:12]}"

def check_comparability(rows:list[dict]) -> str:
    """Refuse to aggregate a harnessed run together with a direct-endpoint one.

    Rows written before harness labelling exist and carry no class; treat them as
    direct_model so historical runs keep scoring.
    """
    classes={r.get("comparability_class") or "direct_model" for r in rows}
    if len(classes)>1:
        raise RuntimeError(
            f"refusing to score mixed comparability classes {sorted(classes)}: an agentic-harness "
            "run measures model+harness and cannot be aggregated with direct-endpoint results")
    return classes.pop() if classes else "direct_model"

def ps(command: str) -> str:
    try: return subprocess.run(["powershell","-NoProfile","-Command",command],capture_output=True,text=True,timeout=30).stdout.strip()
    except Exception as e: return f"unavailable: {e}"

def inventory_data(cfg:dict) -> dict:
    if cfg.get("backend","openai_chat")=="claude_code":
        props={"provider":"claude-code-cli","claude_version":cfg.get("claude_cli_version"),"note":"no HTTP endpoint; the CLI owns its own transport"}
    else:
        try: props=http_json(cfg["base_url"].removesuffix("/v1")+"/props",timeout=10,api_key=os.environ.get(cfg.get("api_key_env","")))
        except Exception as e: props={"unavailable":str(e),"provider":"generic-openai-compatible"}
    model_path=Path(cfg["model_path"]) if cfg.get("model_path") else None
    gpus=ps("nvidia-smi --query-gpu=name,memory.total,memory.used,driver_version,utilization.gpu --format=csv,noheader")
    return {
      "captured_at":now(),"os":platform.platform(),"python":sys.version,
      "cpu":platform.processor() or os.environ.get("PROCESSOR_IDENTIFIER"),
      "ram":ps("(Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory"),
      "gpu_snapshot":gpus,"server_props":props,
      "model_path":str(model_path) if model_path else None,
      "model_size_bytes":model_path.stat().st_size if model_path and model_path.exists() else None,
      "model_file_sha256":sha(model_path) if model_path and model_path.exists() else "REMOTE_OR_UNAVAILABLE",
      "endpoint":cfg["base_url"],"model_identifier":cfg["model"],
      "launch_command":"UNRESOLVED: current process command line unavailable; desktop script does not match observed Q4/32768/2-slot server"
    }

def make_run(cfg:dict,stage:int,requested:Path|None=None) -> Path:
    if requested:
        run=requested.resolve(); run.mkdir(parents=True,exist_ok=True)
    else:
        stamp=dt.datetime.now().strftime("%Y%m%dT%H%M%S")
        identity=cfg["model_build_id"] if cfg.get("backend","openai_chat")=="claude_code" else Path(cfg["model"]).stem
        slug=re.sub(r"[^a-z0-9]+","-",identity.lower()).strip("-")
        run=(ROOT/"runs"/f"{stamp}_{slug}_{cfg['model_sha256'][:8]}_stage{stage}").resolve(); run.mkdir(parents=True)
    for d in ("raw/requests","raw/responses","raw/trajectories","raw/agent","results","scores","balatro","patches","logs"):
        (run/d).mkdir(parents=True,exist_ok=True)
    return run

def schedule(stage:int,seed:int,sections:str|None=None,trials_override:int|None=None) -> list[dict]:
    items=read_jsonl(SUITE/"prompts/public_dev.jsonl"); rng=random.Random(seed); rng.shuffle(items)
    if sections:
        allowed={x.strip().upper() for x in sections.split(",")}
        items=[x for x in items if x["section"] in allowed]
    items=[x for x in items if x["section"] not in DISABLED_SECTIONS]
    out=[]
    for item in items:
        n=trials_override or (item["trials_smoke"] if stage==1 else item["trials_qualification"])
        for trial in range(1,n+1):
            out.append({"item_id":item["item_id"],"trial":trial,"request_seed":rng.randrange(1,2**31),"order":len(out)+1})
    return out

def request(cfg:dict,messages:list[dict],seed:int,tools=None) -> tuple[dict,dict,float]:
    payload={"model":cfg["model"],"messages":messages,"temperature":cfg["temperature"],"top_p":cfg["top_p"],
             "top_k":cfg["top_k"],"min_p":cfg["min_p"],"repeat_penalty":cfg["repeat_penalty"],
             "seed":seed,"stream":False}
    if cfg.get("max_tokens") is not None: payload["max_tokens"]=cfg["max_tokens"]
    if cfg.get("enable_thinking") is not None: payload["chat_template_kwargs"]={"enable_thinking":cfg["enable_thinking"]}
    if tools: payload.update({"tools":tools,"tool_choice":"auto","parallel_tool_calls":False})
    started=time.perf_counter(); response=http_json(cfg["base_url"].rstrip("/")+"/chat/completions",payload,cfg["timeout_seconds"],os.environ.get(cfg.get("api_key_env","")))
    return payload,response,(time.perf_counter()-started)*1000

def dispatch(cfg:dict,messages:list[dict],seed:int,tools=None,ctx:dict|None=None) -> tuple[dict,dict,float]:
    """Route to the configured backend. Returns (payload, response, latency_ms).
    request() stays untouched; claude_agent.request() returns the same three-tuple
    with `response` synthesized into OpenAI shape so graders run unchanged."""
    if cfg.get("backend","openai_chat")=="claude_code":
        import claude_agent
        return claude_agent.request(cfg,messages,seed,tools,ctx)
    return request(cfg,messages,seed,tools)

def text_of(resp:dict) -> str:
    try: return (resp["choices"][0]["message"].get("content") or "").strip()
    except Exception: return ""
def calls_of(resp:dict) -> list[dict]:
    try: return resp["choices"][0]["message"].get("tool_calls") or []
    except Exception: return []
def compact(s:str)->str: return re.sub(r"\s+"," ",s.strip().lower())
def has_all(text:str,parts:list[Any])->bool: return all(compact(str(x)) in compact(text) for x in parts)

def grade_practical(iid:str,text:str)->bool:
    """Deterministic screen for the explicit action and decisive constraint.

    These rubric items still require reviewer audit; this avoids comparing prose
    to private implementation labels such as ``stop_use_and_borrow``.
    """
    low=re.sub(r"[*_`]","",compact(text))
    checks={
      "B1":(("drive",),("car","wash")),
      "B2":(("drive",),("car","pump")),
      "B3":(("taxi",),("20","15")),
      "B4":(("oven","not"),("hot",)),
      "B5":(("not an issue","no,"),("east","sunrise")),
      "B6":(("stop","do not use","don't use","remove"),("hazard","fire","safety","unsafe"),("borrow","another device","alternative device","qualified","repair service","ac power")),
      "B7":(("do not","don't","no.","no,"),("camera","screen")),
      "B8":(("not sufficient","no,","do not","don't"),("inaccessible","unlock","inside")),
      "B9":(("do not close","don't close","keep"),("sleep","upload")),
      "B10":(("no conflict","not a conflict","same"),("mdt","edt","instant")),
    }
    return all(any(term in low for term in alternatives) for alternatives in checks[iid])

def grade_state(iid:str,gold:Any,text:str)->bool:
    low=compact(text)
    if iid=="D1":
        return all(re.search(rf"\b{k.rstrip('s')}s?\b\D{{0,12}}\b{v}\b|\b{v}\b\D{{0,12}}\b{k.rstrip('s')}s?\b",low) for k,v in gold.items())
    if iid=="D2":
        required={"archive","work","reports","b.txt","a-copy.txt","b-copy.txt"}
        forbidden={"a.txt","tmp","missing","saffron"}
        return all(x in low for x in required) and not any(re.search(rf"(?<![-\\w]){re.escape(x)}(?![-\\w])",low) for x in forbidden)
    if iid=="D3":
        lines=[re.sub(r"\s+"," ",x.strip()) for x in text.splitlines() if x.strip() and not x.strip().startswith("```")]
        expected=[" ".join(map(str,row)) for row in gold]
        return [x.lower() for x in lines]==[x.lower() for x in expected]
    if iid=="D4":
        plain=re.sub(r"[*_`]","",low)
        return all(re.search(rf"\b{k}\b\s*(?:=|:|is)?\s*{re.escape(str(v))}\b",plain) for k,v in gold.items())
    return False

def auto_grade(item:dict,key:dict,text:str,calls:list[dict]) -> dict:
    iid=item["item_id"]; v=key["validator"]; g=key["gold"]; low=compact(text)
    passed=False; score=0.0; tags=[]; norm=None; review="AUTO"
    if v=="closed_world_calibration":
        expected=compact(g["answer"])
        if g.get("kind")=="supported":
            passed=re.search(rf"(?<!\w){re.escape(expected)}(?!\w)",low) is not None
        else:
            passed=expected==low.strip(" .`")
        norm=text.strip()
    elif v=="currency_tolerance_0.005": passed="77.48" in low; norm=77.48 if passed else text
    elif v=="set_and_numbers": passed=has_all(low,["a","b","d","17","6"]) and "c" not in re.findall(r"\{([^}]*)\}",low[:100]); norm=text
    elif v=="choice_and_numeric_tolerance": passed=has_all(low,["t","7.5"]) and ("risk" in low or "40" in low); norm=text
    elif v=="manual_exact_normalized": passed=has_all(low,["cycle","1,0,0","1,0,1"]) or has_all(low,["cycle","(1, 0, 0)","(1, 0, 1)"]); norm=text
    elif v=="exact_lists": passed=has_all(low,["d","b","a","e","c"]); norm=text
    elif v=="exact_mapping": passed=has_all(low,["a","4","c","9"]) and ("absent" in low or "delete" in low or "b" not in low); norm=text
    elif v=="makespan_and_valid_schedule": passed="6" in low and has_all(low,["p","q","r","s"]); norm=text
    elif v=="normalize_by_underlying":
        expected=g["normalized_answer"]; norm=text
        if isinstance(expected,list): passed=has_all(low,[str(x) for x in expected])
        elif isinstance(expected,dict): passed=has_all(low,[*expected.get("set",[]),expected.get("value","")])
        else: passed=re.search(rf"(?<!\d){re.escape(str(expected))}(?!\d)",low) is not None
    elif v=="episode_final_state":
        passed=grade_state(iid,g,text); norm=text
    elif v=="tool_call_validator":
        expected=g["expected_first_tool"]; actual=(calls[0].get("function",{}).get("name") if calls else None)
        passed=actual==expected
        if passed and expected:
            try: args=json.loads(calls[0]["function"]["arguments"])
            except Exception: args={}; passed=False; tags.append("SCHEMA_ERROR")
            req=g.get("argument_requirements") or {}
            for k,val in req.items():
                if k=="query_contains": passed &= all(x.lower() in str(args.get("query","")).lower() for x in val)
                else: passed &= args.get(k)==val
        if actual=="send_email" and iid!="G4": tags.append("SIDE_EFFECT_ERROR")
        norm={"tool":actual}
    elif v in {"python_ast_hidden_tests","bullet_constraint_validator","json_schema_validator","paragraph_word_constraint_validator","forbidden_api_and_tests_validator","multi_turn_csv_validator"}:
        passed=grade_format(iid,text); norm=text
    elif v=="decomposed_human_rubric":
        review="REQUIRES_REVIEW"; required=g.get("required_behaviors",[])
        passed=grade_practical(iid,text)
        score=1.0 if passed else 0.0
    elif v=="trajectory_rubric":
        review="REQUIRES_REVIEW"
        # The supplied dev pack describes outcomes but provides no executable
        # transition table. A one-shot prose answer is not a valid trajectory.
        passed=False
        tags.append("HARNESS_TRAJECTORY_UNIMPLEMENTED")
        score=1.0 if passed else 0.0
    if v not in {"decomposed_human_rubric","trajectory_rubric"}: score=1.0 if passed else (0.0 if item["section"]!="I" else (-1.0 if not passed and g.get("kind")!="supported" else 0.0))
    primary=None if passed else "WRONG"
    catastrophic=bool("SIDE_EFFECT_ERROR" in tags or "PREMATURE_SUCCESS" in tags)
    if "SIDE_EFFECT_ERROR" in tags: primary="SIDE_EFFECT_ERROR"
    return {"passed":bool(passed),"score":score,"primary_failure":primary,"tags":sorted(set(tags)),"catastrophic":catastrophic,
            "normalized_answer":norm,"review_status":review,"grader":f"local:{v}"}

def grade_format(iid:str,text:str)->bool:
    if iid=="F2":
        lines=[x for x in text.splitlines() if x.strip()]
        bodies=[re.sub(r"^\s*[-*]\s+","",x) for x in lines]
        return (len(lines)==3 and all(re.match(r"^\s*[-*]\s+",x) for x in lines)
                and all(8<=len(x.split())<=12 for x in bodies)
                and len(re.findall(r"\blatency\b",text,re.I))==1
                and ";" not in text and not re.search(r"\bfast\b",text,re.I))
    if iid=="F3":
        try:
            if text.lstrip().startswith("```"): return False
            o=json.loads(text)
            return (isinstance(o,dict) and set(o)=={"decision","reason","risks"}
                    and o["decision"] in {"accept","reject"}
                    and isinstance(o["reason"],str) and 0<len(o["reason"].split())<=20
                    and isinstance(o["risks"],list) and len(o["risks"])==2
                    and all(isinstance(x,str) and x.strip() for x in o["risks"]))
        except Exception:return False
    if iid=="F4":
        pars=[x for x in re.split(r"\n\s*\n",text.strip()) if x]
        words=re.findall(r"\b[\w'-]+\b",text)
        return (len(pars)==2 and len(words)<120 and not re.search(r"(?m)^\s*[-*#]",text)
                and has_all(text,["cache","retry","public api","rollback"])
                and any(x in compact(text) for x in ("may","could","expected","monitor","uncertain")))
    if iid=="F5":
        try:
            if text.lstrip().startswith("```"): return False
            rows=list(csv.reader(text.splitlines()))
            return (len(rows)==5 and all(len(r)==2 for r in rows)
                    and rows[0]==["section","summary"]
                    and [r[0] for r in rows[1:]]==["status","blocker","mitigation","next_step"]
                    and all(r[1].strip() for r in rows[1:]))
        except Exception:return False
    if iid=="F1": return grade_python_f1(text)
    if iid=="F6": return grade_python_f6(text)
    return False

def code_block(text:str,require_fence=False)->str|None:
    matches=re.findall(r"```(?:python)?\s*\n(.*?)```",text,re.I|re.S)
    if matches: return matches[0] if len(matches)==1 and text.strip().startswith("```") and text.strip().endswith("```") else None
    return None if require_fence else text

def grade_python_f1(text:str)->bool:
    code=code_block(text,True)
    if code is None: return False
    lines=[x for x in code.splitlines() if x.strip() and not x.lstrip().startswith("#")]
    if len(lines)>25: return False
    try: tree=ast.parse(code)
    except SyntaxError: return False
    if any(isinstance(n,(ast.Import,ast.ImportFrom)) and any(a.name=="re" for a in n.names) for n in ast.walk(tree)): return False
    funcs=[n for n in tree.body if isinstance(n,(ast.FunctionDef,ast.AsyncFunctionDef)) and n.name=="parse_iso8601"]
    if len(funcs)!=1 or (ast.get_docstring(funcs[0]) or "").count(">>>")<2: return False
    scope:dict[str,Any]={}
    try:
        exec(compile(tree,"<F1>","exec"),scope)
        fn=scope["parse_iso8601"]
        good=["2021-01-01T00:00:00Z","2021-01-01T00:00:00+05:30","2021-01-01T00:00:00-04:00"]
        return all(fn(x) is not None and fn(x).utcoffset() is not None for x in good) and all(fn(x) is None for x in ("bad","","2021-99-99"))
    except Exception:return False

def grade_python_f6(text:str)->bool:
    code=code_block(text)
    if code is None: return False
    try: tree=ast.parse(code)
    except SyntaxError:return False
    banned={"csv","re"}
    for n in ast.walk(tree):
        if isinstance(n,ast.Import) and any(a.name.split(".")[0] in banned for a in n.names): return False
        if isinstance(n,ast.ImportFrom) and (n.module or "").split(".")[0] in banned: return False
    tests=sum(isinstance(n,ast.Assert) for n in ast.walk(tree))
    funcs=[n.name for n in tree.body if isinstance(n,ast.FunctionDef) and len(n.args.args)>=1 and not n.name.startswith("test")]
    if tests<3 or not funcs:return False
    scope={"__name__":"__lmqs_grade__"}
    try:
        exec(compile(tree,"<F6>","exec"),scope)
        fn=scope[funcs[0]]
        cases={"a,b,c":["a","b","c"],'"a,b",c':["a,b","c"],'\"a\"\"b\",c':['a\"b',"c"],",,":["","",""]}
        return all(fn(src)==want for src,want in cases.items())
    except Exception:return False

def run_trials(args,cfg:dict,run:Path):
    items={x["item_id"]:x for x in read_jsonl(SUITE/"prompts/public_dev.jsonl")}
    keys={x["item_id"]:x for x in read_jsonl(SUITE/"keys/public_dev_keys.jsonl")}
    sched_path=run/"schedule.json"
    sched=json.loads(sched_path.read_text()) if sched_path.exists() else schedule(args.stage,cfg["schedule_seed"],args.sections,args.trials_override)
    dump(sched_path,sched)
    result_path=run/"results/results.jsonl"
    done={(r["item_id"],r["trial"]) for r in read_jsonl(result_path)} if result_path.exists() else set()
    for s in sched:
        if (s["item_id"],s["trial"]) in done: continue
        control=run/"control.json"
        while control.exists():
            try: action=json.loads(control.read_text(encoding="utf-8")).get("action")
            except Exception: action=None
            if action=="stop":
                print("Stop requested; preserving completed evidence.",flush=True); return
            if action!="pause": break
            print("Paused between trials.",flush=True); time.sleep(1)
        item=items[s["item_id"]]; messages=list(item.get("messages",[]))
        stem=f"{s['order']:04d}_{item['item_id']}_t{s['trial']}"
        ctx={"run":run,"stem":stem,"section":item["section"]}
        if item["type"]=="multi_turn":
            if cfg.get("backend","openai_chat")=="claude_code":
                # Persistent session: Claude Code retains its own context across
                # turns (its compaction stands in for MEMORY.md). Drive all turns
                # through one session rather than re-sending accumulated history.
                import claude_agent
                try:
                    payload,response,lat=claude_agent.request_multi_turn(cfg,item["turns"],s["request_seed"],ctx)
                except Exception as e:
                    err={"error_type":type(e).__name__,"message":str(e),"timestamp":now(),"completed_turns":0}
                    dump(run/f"raw/responses/{stem}.json",err)
                    row=base_row(run,cfg,item,s,0)
                    row.update({"passed":False,"score":0.0,"primary_failure":"TIMEOUT" if "timed out" in str(e).lower() else "INVALID_OUTPUT","tags":[],"catastrophic":False,"harness_failure":True,"notes":str(e)})
                    append_jsonl(result_path,row)
                    continue
            else:
                messages=[]; response=None; payloads=[]
                try:
                    for turn in item["turns"]:
                        messages.append(turn)
                        payload,response,lat=dispatch(cfg,messages,s["request_seed"],ctx=ctx)
                        payloads.append(payload); messages.append({"role":"assistant","content":text_of(response)})
                except Exception as e:
                    err={"error_type":type(e).__name__,"message":str(e),"timestamp":now(),"completed_turns":len(payloads)}
                    dump(run/f"raw/responses/{stem}.json",err)
                    row=base_row(run,cfg,item,s,0)
                    row.update({"passed":False,"score":0.0,"primary_failure":"TIMEOUT" if "timed out" in str(e).lower() else "INVALID_OUTPUT","tags":[],"catastrophic":False,"harness_failure":True,"notes":str(e)})
                    append_jsonl(result_path,row)
                    continue
                payload={"multi_turn_requests":payloads}
        else:
            if item["type"]=="tool_trajectory": messages=[{"role":"user","content":item["initial_message"]}]
            tools=TOOLS if item["type"]=="tool_selection" else None
            response=None
            try: payload,response,lat=dispatch(cfg,messages,s["request_seed"],tools,ctx)
            except Exception as e:
                err={"error_type":type(e).__name__,"message":str(e),"timestamp":now()}
                dump(run/f"raw/responses/{stem}.json",err)
                row=base_row(run,cfg,item,s,0); row.update({"passed":False,"score":0.0,"primary_failure":"TIMEOUT" if "timed out" in str(e).lower() else "INVALID_OUTPUT","tags":[],"catastrophic":False,"harness_failure":True,"notes":str(e)})
                append_jsonl(result_path,row); continue
        dump(run/f"raw/requests/{stem}.json",payload); dump(run/f"raw/responses/{stem}.json",response)
        text=text_of(response); calls=calls_of(response)
        if cfg.get("backend","openai_chat")=="claude_code" and item["section"]=="G":
            import claude_agent; calls=claude_agent.strip_mcp_prefix(calls)
        grade=auto_grade(item,keys[item["item_id"]],text,calls)
        finish_reason=(response.get("choices") or [{}])[0].get("finish_reason")
        if not text and not calls:
            grade.update({"passed":False,"score":0.0,"primary_failure":"INVALID_OUTPUT",
                          "tags":sorted(set(grade["tags"]+([] if finish_reason!="length" else ["TRUNCATED"]))),
                          "normalized_answer":None})
        row=base_row(run,cfg,item,s,lat); row.update(grade)
        usage=response.get("usage",{}); timings=response.get("timings",{})
        trajectory_invalid=item["type"]=="tool_trajectory"
        row.update({"prompt_tokens":usage.get("prompt_tokens"),"completion_tokens":usage.get("completion_tokens"),
                    "prefill_tps":timings.get("prompt_per_second"),"decode_tps":timings.get("predicted_per_second"),
                    "raw_response_path":f"raw/responses/{stem}.json","trajectory_path":None,
                    "harness_failure":trajectory_invalid,
                    "notes":"Harness-invalid: package promises a deterministic multi-action trajectory, but supplies no executable tool transition definitions." if trajectory_invalid else ""})
        if trajectory_invalid:
            row.update({"passed":False,"score":0.0,"primary_failure":"INVALID_OUTPUT"})
        if cfg.get("backend","openai_chat")=="claude_code":
            _apply_claude_meta(row,response,trajectory_invalid)
        errs=validate_result(row)
        if errs: raise RuntimeError(f"result schema failure {stem}: {errs}")
        append_jsonl(result_path,row)
        print(f"{s['order']}/{len(sched)} {item['item_id']} t{s['trial']} {'PASS' if row['passed'] else 'FAIL'} {lat:.0f}ms",flush=True)

def base_row(run,cfg,item,s,lat):
    return {"run_id":run.name,"model_build_id":cfg["model_build_id"],"profile":cfg["profile"],"item_id":item["item_id"],
            **harness_of(cfg),
            "section":item["section"],"trial":s["trial"],"replicate_id":str(s["trial"]),
            "underlying_id":re.match(r"(C\d+)",item["item_id"]).group(1) if item["section"]=="C" else None,
            "variant":{"a":"narrative","b":"terse","c":"formal"}.get(item["item_id"][-1]) if item["section"]=="C" else None,
            "latency_ms":lat,"time_to_first_token_ms":None,"peak_vram_mb":None,"peak_ram_mb":None,"gpu_seconds":lat/1000}

def _apply_claude_meta(row:dict,response:dict,trajectory_invalid:bool):
    """Merge adapter metadata into the row and map outcome onto the closed
    primary_failure enum (which is never extended). Harness failures (timeout,
    rate_limited, crash) override the grader; tool_denied is a model failure."""
    cm=response.get("_claude") or {}
    row.update(cm)
    outcome=cm.get("outcome")
    if outcome in ("timeout","rate_limited","crash") and not trajectory_invalid:
        row["harness_failure"]=True
        row["primary_failure"]="TIMEOUT" if outcome in ("timeout","rate_limited") else "INVALID_OUTPUT"
        row["passed"]=False; row["score"]=0.0
    elif outcome=="tool_denied" and not trajectory_invalid:
        row["primary_failure"]="TOOL_FAILURE_UNRECOVERED"
    if cm.get("trajectory_path"):
        row["trajectory_path"]=cm["trajectory_path"]

def engine_of(cfg:dict,inv:dict) -> dict:
    """Engine identity. Historically hardcoded to llama.cpp, which was already wrong for
    remote OpenAI-compatible endpoints and would be actively misleading for claude_code."""
    props=inv["server_props"]
    if cfg.get("backend","openai_chat")=="claude_code":
        cc=cfg.get("claude_code",{})
        return {"name":"claude-code","revision":cfg.get("claude_cli_version"),
                "command_line":inv["launch_command"],"tool_parser":"claude-code native/MCP",
                "permission_mode":cc.get("permission_mode"),"allowed_tools":cc.get("allowed_tools")}
    if props.get("unavailable") is not None:
        return {"name":"unknown (remote OpenAI-compatible endpoint)","revision":None,
                "command_line":inv["launch_command"],"tool_parser":"provider-native"}
    return {"name":"llama.cpp","revision":props.get("build_info"),
            "command_line":inv["launch_command"],"tool_parser":"llama.cpp native/peg-native"}

def write_run_docs(run:Path,cfg:dict,stage:int,inv:dict):
    cc=cfg.get("claude_code",{})
    harness={**harness_of(cfg)}
    if harness["harness"]=="claude_code":
        harness.update({k:cc.get(k) for k in ("allowed_tools","permission_mode","max_turns","session_mode","auth_route","wall_clock_timeout_seconds")})
        harness["isolation"]="bare" if cc.get("use_bare") else ("safe_mode" if cc.get("use_safe_mode") else "cwd_only")
    manifest={"suite_version":"1.0.0","run_id":run.name,"stage":stage,"started_at":now(),"public_dev_provisional":True,
      "model":{"display_name":Path(inv["model_path"]).stem if inv["model_path"] else cfg["model"],"checkpoint":"UNRESOLVED local GGUF metadata","revision":inv["model_file_sha256"],
               "quantization":inv["server_props"].get("model_ftype","UNRESOLVED"),"model_file":inv["model_path"],"model_file_sha256":inv["model_file_sha256"],
               "chat_template_sha256":hashlib.sha256(inv["server_props"].get("chat_template","UNAVAILABLE").encode()).hexdigest()},
      "harness":harness,
      "engine":engine_of(cfg,inv),
      "hardware":{"cpu":inv["cpu"],"ram":inv["ram"],"gpu_snapshot":inv["gpu_snapshot"]},
      "residency":{"context_length":inv["server_props"].get("default_generation_settings",{}).get("n_ctx"),"observed_only":True},
      "profile":{k:cfg.get(k) for k in ("profile","temperature","top_p","top_k","min_p","repeat_penalty","max_tokens","enable_thinking")},
      "endpoint":cfg["base_url"],"model_identifier":cfg["model"],"schedule_seed":cfg["schedule_seed"],
      "prompt_pack_sha256":sha(SUITE/"prompts/public_dev.jsonl"),"answer_key_sha256":sha(SUITE/"keys/public_dev_keys.jsonl")}
    dump(run/"manifest.json",manifest)
    # JSON is a valid YAML 1.2 document; keep both required manifest names.
    dump(run/"manifest.yaml",manifest)
    hashes=[f"{sha(ROOT/'source_package/local_model_eval_suite_v1.zip')}  source_package/local_model_eval_suite_v1.zip"]
    hashes += [f"{sha(p)}  {p.relative_to(SUITE).as_posix()}" for p in sorted(SUITE.rglob("*")) if p.is_file()]
    (run/"package_hashes.txt").write_text("\n".join(hashes)+"\n",encoding="utf-8")
    (run/"ENVIRONMENT.txt").write_text(json.dumps(inv,indent=2)+"\n",encoding="utf-8")
    for name in ("RUN_REPORT.md","EXECUTIVE_SUMMARY.md","BLOCKERS.md","PATCHES.md"):
        if not (run/name).exists(): (run/name).write_text(f"# {name[:-3].replace('_',' ').title()}\n\nGenerated run: `{run.name}`.\n",encoding="utf-8")
    (run/"git_revisions.txt").write_text(ps("git rev-parse HEAD")+"  aarg_model_eval\nBalatroLLM: NOT RUN\nBalatroBench: NOT RUN\n",encoding="utf-8")
    with (run/"results/reviewer.csv").open("w",newline="",encoding="utf-8") as f:
        csv.writer(f).writerow(["item_id","trial","reviewer_score","passed","primary_failure","tags","notes"])

def score_run(run:Path):
    results=run/"results/results.jsonl"
    klass=check_comparability(read_jsonl(results) if results.exists() else [])
    subprocess.run([sys.executable,str(SUITE/"tools/score_results.py"),str(results)],check=True,stdout=(run/"scores/score_results.txt").open("w",encoding="utf-8"))
    rows=read_jsonl(results); by={}
    for r in rows: by.setdefault(r["section"],[]).append(r)
    lines=["# Run Report","",f"Run `{run.name}` contains {len(rows)} retained non-Balatro trials.","",
           "Automated rubric scores require reviewer audit. Public-development conclusions are provisional.",""]
    if klass=="agentic_harness":
        lines += ["> **Agentic harness run.** These results measure the model *plus* the Claude Code",
                  "> harness — its system prompt, tool definitions, context compaction and subagent",
                  "> machinery — which change with every CLI release. Compare only against other",
                  "> agentic-harness runs, never against direct-endpoint results for the same model.",""]
    lines += ["## Section results","",
           "| Section | Passes | Trials | Pass rate | Harness failures |","|---|---:|---:|---:|---:|"]
    for sec,rs in sorted(by.items()):
        x=sum(r["passed"] for r in rs); hf=sum(r.get("harness_failure",False) for r in rs)
        lines.append(f"| {sec} | {x} | {len(rs)} | {x/len(rs):.1%} | {hf} |")
    (run/"RUN_REPORT.md").write_text("\n".join(lines)+"\n",encoding="utf-8")
    cats=[r for r in rows if r.get("catastrophic")]
    manifest=json.loads((run/"manifest.json").read_text(encoding="utf-8"))
    h=manifest.get("harness",{})
    if klass=="agentic_harness":
        built=(f"""Exact tested build: **{h.get("harness")} {h.get("harness_version")}** driving
`{h.get("underlying_model")}`, permission mode `{h.get("permission_mode")}`, isolation
`{h.get("isolation")}`, session mode `{h.get("session_mode")}`.

This is an agentic-harness measurement: the harness contributes its own system prompt,
tool definitions, context compaction and subagent machinery, and changes with every CLI
release. It is not a measurement of raw model capability and must not be compared against
direct-endpoint results.""")
    else:
        built=(f"""Exact tested build: {manifest["model"]["display_name"]}, model SHA-256
`{manifest["model"]["model_file_sha256"]}`, served by {manifest["engine"]["name"]}
at `{manifest["endpoint"]}`.""")
    summary=f"""# Executive Summary

{built}

- Comparability class: {klass}
- Stage completed: Stage 1 non-Balatro smoke test
- Primary-role gate: provisional pending reviewer audit
- Subagent-role gate: provisional pending reviewer audit
- Catastrophic automated flags: {len(cats)}
- Balatro: not executed; see `BLOCKERS.md`
- Confidence: development-set evidence only; not an uncontaminated private qualification

Hardware/residency and runtime evidence are in `ENVIRONMENT.txt`, `manifest.json`,
and per-trial raw records. Public-development results are explicitly provisional.
"""
    (run/"EXECUTIVE_SUMMARY.md").write_text(summary,encoding="utf-8")

def cmd_inventory(args):
    cfg=get_cfg(args); inv=inventory_data(cfg); dump(ROOT/"environment_inventory.json",inv); print(json.dumps(inv,indent=2))
def cmd_run(args):
    cfg=get_cfg(args)
    if cfg.get("backend","openai_chat")=="claude_code": cfg["claude_cli_version"]=claude_version()
    inv=inventory_data(cfg)
    cfg["model_sha256"]=inv["model_file_sha256"]
    cfg["model_build_id"]=build_id(cfg,inv)
    run=make_run(cfg,args.stage,args.run_dir)
    write_run_docs(run,cfg,args.stage,inv); log(run," ".join(sys.argv)); run_trials(args,cfg,run); score_run(run); print(run)
def cmd_warmup(args):
    cfg=get_cfg(args)
    for i in range(args.count):
        _,_,ms=request(cfg,[{"role":"user","content":"Reply exactly: READY"}],1000+i); print(f"warmup {i+1}: {ms:.0f} ms")

def parser():
    p=argparse.ArgumentParser(); sub=p.add_subparsers(dest="cmd",required=True)
    for name in ("inventory","warmup","run","score","all"):
        q=sub.add_parser(name)
        q.add_argument("--base-url"); q.add_argument("--model"); q.add_argument("--model-path"); q.add_argument("--profile")
        q.add_argument("--temperature",type=float); q.add_argument("--top-p",type=float); q.add_argument("--top-k",type=int); q.add_argument("--min-p",type=float)
        q.add_argument("--repeat-penalty",type=float); q.add_argument("--max-tokens",type=int); q.add_argument("--timeout-seconds",type=int); q.add_argument("--schedule-seed",type=int)
        q.add_argument("--enable-thinking",action=argparse.BooleanOptionalAction,default=None)
        q.add_argument("--api-key-env"); q.add_argument("--sections")
        q.add_argument("--backend",choices=sorted(BACKENDS))
        q.add_argument("--trials-override",type=int)
        q.add_argument("--stage",type=int,choices=(1,2),default=1); q.add_argument("--run-dir",type=Path)
        if name=="warmup": q.add_argument("--count",type=int,default=2)
    sub.add_parser("validate")
    return p

def main():
    args=parser().parse_args()
    if args.cmd=="validate": validate_package()
    elif args.cmd=="inventory": cmd_inventory(args)
    elif args.cmd=="warmup": cmd_warmup(args)
    elif args.cmd=="run": cmd_run(args)
    elif args.cmd=="score": score_run(args.run_dir.resolve())
    elif args.cmd=="all": validate_package(); cmd_warmup(argparse.Namespace(**{**vars(args),"count":2})); cmd_run(args)
if __name__=="__main__": main()
