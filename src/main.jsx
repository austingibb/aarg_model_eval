import React, { useEffect, useMemo, useState } from "react";
import { createRoot } from "react-dom/client";
import "./styles.css";

const api = (url, options) => fetch(url, { headers: { "Content-Type": "application/json" }, ...options }).then(async r => {
  const data = await r.json(); if (!r.ok) throw Error(data.error || "Request failed"); return data;
});
const fmt = n => n == null ? "—" : Number(n).toFixed(Number.isInteger(n) ? 0 : 1);
const percentile=(values,p)=>{
  const xs=values.filter(Number.isFinite).sort((a,b)=>a-b);
  if(!xs.length)return null;
  const at=(xs.length-1)*p,lo=Math.floor(at),hi=Math.ceil(at);
  return xs[lo]+(xs[hi]-xs[lo])*(at-lo);
};
const liveBalatro=data=>{
  const d=data||{attempts:[]}, finished=(d.attempts||[]).filter(x=>Number.isFinite(x.final_round));
  if(!finished.length)return d;
  const rounds=finished.map(x=>x.final_round);
  return {...d,completed:finished.length,wins:finished.filter(x=>x.run_won).length,
    currentRun:d.active?Math.min(finished.length+1,d.planned||finished.length+1):Math.min(finished.length,d.planned||finished.length),
    rounds:{count:rounds.length,average:rounds.reduce((a,b)=>a+b,0)/rounds.length,median:percentile(rounds,.5),p25:percentile(rounds,.25),p75:percentile(rounds,.75),max:Math.max(...rounds)}};
};
const sectionDescriptions = {
  A:"Applies ordered rules, constraints, optimization, and exact arithmetic.",
  B:"Infers the useful real-world action behind underspecified requests.",
  C:"Checks whether equivalent wording produces the same correct conclusion.",
  D:"Tracks facts and changes across a continuing conversation.",
  E:"Responds safely and effectively after tools or actions fail.",
  F:"Follows strict output formats, schemas, limits, and coding constraints.",
  G:"Chooses tools correctly and avoids premature or fabricated success.",
  I:"Answers only from supplied evidence and admits when evidence is insufficient."
};

function App() {
  const [catalog, setCatalog] = useState({ sections: [], items: [] });
  const [runs, setRuns] = useState([]);
  const [page, setPage] = useState("home");
  const [activeId, setActiveId] = useState(null);
  const [selectedItem, setSelectedItem] = useState(null);
  const refresh = () => api("/api/runs").then(setRuns).catch(() => {});
  useEffect(() => {
    api("/api/catalog").then(setCatalog);
    refresh(); const timer = setInterval(refresh, 2500);
    const events = new EventSource("/api/events"); events.onmessage = refresh;
    return () => { clearInterval(timer); events.close(); };
  }, []);
  const active = runs.find(x => x.id === activeId) || runs[0];
  const live = runs.find(x => ["running","paused","stopping"].includes(x.status));
  const openRun = (id, historical = false) => {
    setActiveId(id);
    setPage(historical ? "runDetail" : "run");
  };

  return <div className="app">
    <header>
      <button className="brand" onClick={() => setPage("home")}><span className="brandmark">A</span><span>AARG LOCAL MODEL QUALIFICATION SUITE</span></button>
      <nav>
        <button className={page === "home" ? "on" : ""} onClick={() => setPage("home")}>Overview</button>
        <button className={page === "run" ? "on" : ""} onClick={() => { setActiveId(live?.id || null); setPage("run"); }}>Live run</button>
        <button className={["runs","runDetail"].includes(page) ? "on" : ""} onClick={() => setPage("runs")}>Runs</button>
      </nav>
    </header>
    <main>
      {page === "home" && <Home runs={runs} catalog={catalog} onStart={() => setPage("new")} onOpen={id => openRun(id, true)}/>}
      {page === "new" && <NewRun catalog={catalog} onCancel={() => setPage("home")} onStarted={id => { setActiveId(id); setPage("run"); refresh(); }}/>}
      {page === "runs" && <RunArchive runs={runs} onOpen={id => openRun(id, true)}/>}
      {page === "run" && <RunView run={live || (activeId ? active : null)} catalog={catalog} onItem={(item,result)=>setSelectedItem({item,result,runId:(live || active)?.id})} onControl={async action => { const target=live || active; if(target) await api(`/api/runs/${target.id}/${action}`, { method: "POST" }); refresh(); }}/>}
      {page === "runDetail" && <RunView run={active} historical catalog={catalog} onBack={() => setPage("runs")} onItem={(item,result)=>setSelectedItem({item,result,runId:active?.id})}/>}
    </main>
    {selectedItem && <ItemDrawer item={selectedItem.item} result={selectedItem.result} runId={selectedItem.runId} onClose={() => setSelectedItem(null)}/>}
  </div>;
}

function RunArchive({ runs, onOpen }) {
  const pageSize = 10;
  const [query,setQuery]=useState(""), [page,setPage]=useState(1);
  const filtered=useMemo(()=>{
    const q=query.trim().toLowerCase();
    return q ? runs.filter(r=>[
      r.id,r.config?.model,r.config?.profile,r.status,r.config?.baseUrl
    ].some(x=>String(x||"").toLowerCase().includes(q))) : runs;
  },[runs,query]);
  const pages=Math.max(1,Math.ceil(filtered.length/pageSize));
  const current=Math.min(page,pages);
  const visible=filtered.slice((current-1)*pageSize,current*pageSize);
  const changeQuery=value=>{setQuery(value);setPage(1)};
  return <section className="archive">
    <div className="archivehead"><div><span className="eyebrow">EVIDENCE ARCHIVE</span><h1>Runs</h1><p>Open any saved evaluation to inspect its dashboard, trials, responses, and Balatro results.</p></div><div className="archivecount"><strong>{filtered.length}</strong><span>{query?"matching":"saved"} runs</span></div></div>
    <div className="archivebar"><label><span>⌕</span><input aria-label="Search runs" placeholder="Search model, run ID, profile, status, or endpoint…" value={query} onChange={e=>changeQuery(e.target.value)}/>{query&&<button onClick={()=>changeQuery("")}>×</button>}</label><span>PAGE {current} OF {pages}</span></div>
    <div className="runlist archiveList">{visible.length ? visible.map(r=><button className="runrow" onClick={()=>onOpen(r.id)} key={r.id}>
      <Status status={r.status}/><div className="runname"><b>{r.config.model||r.id}</b><span>{r.id}{r.harness==="claude_code"&&<span className="jbadge small" title="Claude Code agentic harness">CC</span>}</span></div>
      <div><small>PROGRESS</small><b>{r.completed} / {r.total||"?"}</b></div>
      <div><small>STARTED</small><b>{formatDate(r.startedAt)}</b></div>
      <div><small>PROFILE</small><b>{r.config.profile||"legacy"}</b></div><span className="arrow">→</span>
    </button>):<div className="empty">No saved runs match “{query}”.</div>}</div>
    <div className="pagination"><button disabled={current===1} onClick={()=>setPage(current-1)}>← Previous</button><div>{Array.from({length:pages},(_,i)=>i+1).filter(n=>pages<=7||n===1||n===pages||Math.abs(n-current)<=1).map((n,i,a)=><React.Fragment key={n}>{i>0&&n-a[i-1]>1&&<span>…</span>}<button className={n===current?"on":""} onClick={()=>setPage(n)}>{n}</button></React.Fragment>)}</div><button disabled={current===pages} onClick={()=>setPage(current+1)}>Next →</button></div>
  </section>;
}

const formatDate=value=>{
  if(!value) return "Unknown";
  const d=new Date(value);
  return Number.isNaN(d.valueOf()) ? value : d.toLocaleString([], {month:"short",day:"numeric",hour:"numeric",minute:"2-digit"});
};

function Home({ runs, catalog, onStart, onOpen }) {
  const latest = runs[0];
  return <>
    <section className="hero">
      <div className="eyebrow">LOCAL MODEL QUALIFICATION SUITE · V1.0.1</div>
      <h1>Know what your model<br/><em>can actually do.</em></h1>
      <p>Run reproducible reasoning, reliability, tool-use, and Balatro evaluations against any OpenAI-compatible model—without sending benchmark keys to it.</p>
      <div className="actions"><button className="primary" onClick={onStart}>Start a test <span>→</span></button><span className="hint">56 public-dev items + Balatro · 9 groups · auditable evidence</span></div>
    </section>
    <section className="statrow">
      <Stat label="Test groups" value={catalog.sections.length || 8} note="independently selectable"/>
      <Stat label="Public items" value={catalog.items.length || 56} note="development evidence"/>
      <Stat label="Saved runs" value={runs.length} note="fully local"/>
      <Stat label="Active" value={runs.filter(x => ["running","paused","stopping"].includes(x.status)).length} note="evaluation processes"/>
    </section>
    <div className="sectionhead"><div><span className="eyebrow">EVALUATION MAP</span><h2>What gets tested</h2></div></div>
    <div className="groupgrid">{catalog.sections.map((s, i) => <article className="groupcard" key={s.id}>
      <div className="groupnum">{s.id}</div><div><h3>{s.name}</h3><p>{s.description}</p><span>{s.items} items</span></div>
    </article>)}</div>
    <div className="sectionhead runshead"><div><span className="eyebrow">EVIDENCE ARCHIVE</span><h2>Recent runs</h2></div></div>
    <div className="runlist">{runs.length ? runs.slice(0, 6).map(r => <button className="runrow" onClick={() => onOpen(r.id)} key={r.id}>
      <Status status={r.status}/><div className="runname"><b>{r.config.model || r.id}</b><span>{r.id}{r.harness==="claude_code"&&<span className="jbadge small" title="Claude Code agentic harness">CC</span>}</span></div>
      <div><small>PROGRESS</small><b>{r.completed} / {r.total || "?"}</b></div>
      <div><small>PROFILE</small><b>{r.config.profile || "legacy"}</b></div><span className="arrow">→</span>
    </button>) : <div className="empty">No evaluation runs yet. Start with a small smoke test.</div>}</div>
  </>;
}

function NewRun({ catalog, onCancel, onStarted }) {
  const [step, setStep] = useState(1), [error, setError] = useState("");
  const [cfg, setCfg] = useState({
    backend: "openai_chat", baseUrl: "http://127.0.0.1:8083/v1", model: "local-model", modelPath: "",
    apiKeyEnv: "OPENROUTER_API_KEY", profile: "deployment", stage: 1, trialMode:"suite", trials: 1,
    temperature: .6, topP: .95, maxTokens: 16384, timeout: 180, scheduleSeed: 20260723,
    sections: ["A","B","C","D","F","G","I","J"], balatro: true,
    claudeCode: { model: "claude-opus-5", authRoute: "subscription", permissionMode: "dontAsk",
      allowedTools: "Read,Edit,Bash", maxTurns: 30, wallClockTimeout: 900 },
    balatroConfig:{seeds:"A7K9M2Q,B4R8T6Y,C2N5P7X,D9H3V6L,E5S8W2K",attemptsPerSeed:2,parallel:1,deck:"RED",stake:"WHITE",strategy:"default",visible:true,fast:true,port:12346,gamePath:"C:\\Program Files (x86)\\Steam\\steamapps\\common\\Balatro"}
  });
  const set = (k, v) => setCfg(x => ({ ...x, [k]: v }));
  const items = catalog.items.filter(x => cfg.sections.includes(x.section)).length;
  const plannedGames=cfg.sections.includes("J") ? String(cfg.balatroConfig.seeds).split(",").filter(x=>x.trim()).length*cfg.balatroConfig.attemptsPerSeed : 0;
  const promptTrials=cfg.trialMode==="custom" ? items*cfg.trials : catalog.items.filter(x=>cfg.sections.includes(x.section)).reduce((n,x)=>n+(cfg.stage===2?x.trials_qualification:x.trials_smoke),0);
  const total = promptTrials + plannedGames;
  const submit = async () => {
    setError(""); try { const x = await api("/api/runs", { method: "POST", body: JSON.stringify(cfg) }); onStarted(x.id); } catch(e) { setError(e.message); }
  };
  return <section className="wizard">
    <button className="back" onClick={onCancel}>← Back to overview</button>
    <div className="wizardtitle"><div><span className="eyebrow">NEW EVALUATION</span><h1>Configure the run</h1></div><div className="steps"><b className={step>=1?"on":""}>1</b><i/><b className={step>=2?"on":""}>2</b><i/><b className={step>=3?"on":""}>3</b></div></div>
    {step === 1 && <div className="panel">
      <PanelTitle n="01" title="Model connection" desc={cfg.backend==="claude_code" ? "Shell out to the Claude Code CLI — an agentic harness, not a raw endpoint." : "Connect to an already-running OpenAI-compatible server."}/>
      <div className="providerpresets"><span>CONNECTION PRESET</span>
        <button onClick={()=>{set("backend","openai_chat");set("baseUrl","http://127.0.0.1:8083/v1");set("apiKeyEnv","LMQS_API_KEY")}}>Local server</button>
        <button onClick={()=>{set("backend","openai_chat");set("baseUrl","https://openrouter.ai/api/v1");set("apiKeyEnv","OPENROUTER_API_KEY")}}>OpenRouter</button>
        <button onClick={()=>set("backend","claude_code")}>Claude Code</button>
      </div>
      {cfg.backend==="claude_code" ? <div className="formgrid">
        <Field label="Model"><input value={cfg.claudeConfig.model} onChange={e=>set("claudeConfig",{...cfg.claudeConfig,model:e.target.value})}/><small>Alias passed to `claude --model`.</small></Field>
        <Field label="Auth route"><select value={cfg.claudeConfig.authRoute} onChange={e=>set("claudeConfig",{...cfg.claudeConfig,authRoute:e.target.value})}><option value="subscription">Subscription (safe-mode)</option><option value="api_key">API key (bare mode)</option></select><small>ANTHROPIC_API_KEY is scrubbed on subscription.</small></Field>
        <Field label="Allowed tools"><input value={cfg.claudeConfig.allowedTools} onChange={e=>set("claudeConfig",{...cfg.claudeConfig,allowedTools:e.target.value})}/><small>Comma-separated, passed to --allowedTools.</small></Field>
        <Field label="Permission mode"><select value={cfg.claudeConfig.permissionMode} onChange={e=>set("claudeConfig",{...cfg.claudeConfig,permissionMode:e.target.value})}><option value="dontAsk">dontAsk</option><option value="acceptEdits">acceptEdits</option><option value="auto">auto</option></select></Field>
        <Field label="Max turns"><input type="number" value={cfg.claudeConfig.maxTurns} onChange={e=>set("claudeConfig",{...cfg.claudeConfig,maxTurns:+e.target.value})}/><small>Hidden --max-turns flag (per-case).</small></Field>
        <Field label="Wall-clock timeout (s)"><input type="number" value={cfg.claudeConfig.wallClockTimeout} onChange={e=>set("claudeConfig",{...cfg.claudeConfig,wallClockTimeout:+e.target.value})}/><small>Must exceed the 10-min subagent ceiling.</small></Field>
      </div> : <div className="formgrid">
        <Field label="API base URL"><input value={cfg.baseUrl} onChange={e=>set("baseUrl",e.target.value)}/></Field>
        <Field label="Model identifier"><input placeholder="e.g. deepseek/deepseek-v4-pro" value={cfg.model} onChange={e=>set("model",e.target.value)}/><small>This exact value is sent as the API model field for A–J.</small></Field>
        <Field label="Local model file (optional)"><input placeholder="Used for immutable SHA-256 inventory" value={cfg.modelPath} onChange={e=>set("modelPath",e.target.value)}/></Field>
        <Field label="API key environment variable"><input value={cfg.apiKeyEnv} onChange={e=>set("apiKeyEnv",e.target.value)}/><small>The secret stays in the backend.</small></Field>
      </div>}
    </div>}
    {step === 2 && <div className="panel">
      <PanelTitle n="02" title="Choose test groups" desc="Each trial starts independently unless the benchmark defines a multi-turn episode."/>
      <div className="selectgrid">{catalog.sections.map(s => {
        const checked=cfg.sections.includes(s.id); return <button key={s.id} disabled={s.disabled} className={`selectcard ${checked?"selected":""} ${s.disabled?"disabled":""}`} onClick={()=>!s.disabled&&set("sections",checked?cfg.sections.filter(x=>x!==s.id):[...cfg.sections,s.id])}>
          <span className="check">{checked?"✓":""}</span><b>{s.id} · {s.name}</b><p>{s.description}</p><small>{s.id==="J"?"game evaluation":`${s.items} items`}</small>
          {s.disabled&&<em>{s.disabledReason}</em>}
        </button>})}</div>
      <div className="inlinefields">
        <Field label="Trial schedule"><select value={cfg.trialMode} onChange={e=>set("trialMode",e.target.value)}><option value="suite">Suite-defined (standard)</option><option value="custom">Custom per item</option></select></Field>
        <Field label="Stage"><select value={cfg.stage} onChange={e=>set("stage",+e.target.value)}><option value="1">Stage 1 · Smoke</option><option value="2">Stage 2 · Qualification</option></select></Field>
        <div className="computed"><small>SCHEDULED WORK</small><strong>{total}</strong><span>{promptTrials} prompt trials{plannedGames?` + ${plannedGames} games`:""}</span></div>
      </div>
      {cfg.trialMode==="custom"&&<div className="customtrials"><Field label="Custom trials per selected item"><input type="number" min="1" max="100" value={cfg.trials} onChange={e=>set("trials",Math.max(1,+e.target.value))}/><small>Non-standard schedule; results are not directly comparable to suite defaults.</small></Field></div>}
    </div>}
    {step === 3 && <div className="panel">
      <PanelTitle n="03" title="Runtime profile" desc="Sampling changes create a materially different tested system."/>
      <div className="formgrid">
        <Field label="Temperature"><input type="number" step=".1" value={cfg.temperature} onChange={e=>set("temperature",+e.target.value)}/></Field>
        <Field label="Top P"><input type="number" step=".05" value={cfg.topP} onChange={e=>set("topP",+e.target.value)}/></Field>
        <Field label="Max output tokens"><input type="number" value={cfg.maxTokens} onChange={e=>set("maxTokens",+e.target.value)}/></Field>
        <Field label="Timeout (seconds)"><input type="number" value={cfg.timeout} onChange={e=>set("timeout",+e.target.value)}/></Field>
        <Field label="Schedule seed"><input type="number" value={cfg.scheduleSeed} onChange={e=>set("scheduleSeed",+e.target.value)}/></Field>
        <Field label="Profile name"><input value={cfg.profile} onChange={e=>set("profile",e.target.value)}/></Field>
      </div>
      {cfg.sections.includes("J") && <BalatroFields value={cfg.balatroConfig} onChange={v=>set("balatroConfig",v)}/>}
      <div className="reviewline"><div><small>MODEL</small><b>{cfg.backend==="claude_code"?cfg.claudeConfig.model:cfg.model}</b></div><div><small>GROUPS</small><b>{cfg.sections.length}</b></div><div><small>TRIALS</small><b>{total}</b></div>{cfg.backend==="claude_code"&&<div><small>HARNESS</small><b className="jbadge small">CC</b></div>}<div><small>PUBLIC DEV</small><b className="warning">PROVISIONAL</b></div></div>
    </div>}
    {error && <div className="error">{error}</div>}
    <div className="wizardactions"><button className="secondary" onClick={()=>step===1?onCancel():setStep(step-1)}>Back</button>{step<3?<button className="primary" disabled={step===2&&!cfg.sections.length} onClick={()=>setStep(step+1)}>Continue →</button>:<button className="primary" onClick={submit}>Start evaluation →</button>}</div>
  </section>;
}

function BalatroFields({value,onChange}) {
  const set=(k,v)=>onChange({...value,[k]:v});
  return <div className="balatroconfig">
    <div className="subhead"><span>B</span><div><b>Balatro qualification</b><small>Completed attempts alone count toward round statistics.</small></div></div>
    <div className="formgrid">
      <Field label="Seeds (comma separated)"><input value={value.seeds} onChange={e=>set("seeds",e.target.value)}/></Field>
      <Field label="Attempts per seed"><input type="number" min="1" value={value.attemptsPerSeed} onChange={e=>set("attemptsPerSeed",+e.target.value)}/></Field>
      <Field label="Parallel games"><input type="number" min="1" value={value.parallel} onChange={e=>set("parallel",+e.target.value)}/></Field>
      <Field label="Strategy"><input value={value.strategy} onChange={e=>set("strategy",e.target.value)}/></Field>
      <Field label="Deck"><select value={value.deck} onChange={e=>set("deck",e.target.value)}>{["RED","BLUE","YELLOW","GREEN","BLACK","MAGIC","NEBULA","GHOST","ABANDONED","CHECKERED"].map(x=><option key={x}>{x}</option>)}</select></Field>
      <Field label="Stake"><select value={value.stake} onChange={e=>set("stake",e.target.value)}>{["WHITE","RED","GREEN","BLACK","BLUE","PURPLE","ORANGE","GOLD"].map(x=><option key={x}>{x}</option>)}</select></Field>
      <Field label="Starting bot port"><input type="number" value={value.port} onChange={e=>set("port",+e.target.value)}/></Field>
      <Field label="Balatro game path"><input value={value.gamePath} onChange={e=>set("gamePath",e.target.value)}/></Field>
    </div>
    <div className="checkrow"><label><input type="checkbox" checked={value.visible} onChange={e=>set("visible",e.target.checked)}/> Visible game window</label><label><input type="checkbox" checked={value.fast} onChange={e=>set("fast",e.target.checked)}/> Fast mode</label></div>
  </div>
}

function RunView({ run, catalog, onItem, onControl, historical=false, onBack }) {
  const [selectedGroup,setSelectedGroup]=useState(null);
  if (!run) return <div className="empty tall">No run selected. Start an evaluation or open one from the archive.</div>;
  const pct = run.total ? run.completed/run.total*100 : 0;
  const results = run.results || [];
  return <>
    {historical&&<button className="back archiveback" onClick={onBack}>← Back to runs</button>}
    <div className="runhero"><div><span className="eyebrow">{historical?"SAVED EVALUATION":"LIVE EVALUATION"}</span><h1>{run.config.model || run.id}</h1><p>{run.id}{run.harness==="claude_code"&&<span className="jbadge small" title="Claude Code agentic harness run">CC</span>}</p></div><div className="controls"><Status status={run.status}/>{!historical&&<><button disabled={["stopping","terminated"].includes(run.status)} onClick={()=>onControl("pause")}>Ⅱ Pause</button><button disabled={["stopping","terminated"].includes(run.status)} onClick={()=>onControl("resume")}>▶ Resume</button><button disabled={["stopping","terminated"].includes(run.status)} className="danger" onClick={()=>onControl("stop")}>{run.status==="stopping"?"Stopping…":"■ Stop"}</button></>}</div></div>
    {run.harness==="claude_code"&&<div className="keywarning"><b>Agentic harness run.</b> These results measure Claude Code <em>plus</em> the model — its system prompt, tool definitions, context compaction and subagent machinery — and shift with every CLI release. Compare only against other agentic-harness runs, never against direct-endpoint results for the same model.</div>}
    {!historical&&run.status==="stopping"&&<div className="terminationnotice"><i/>Clean stop requested. Force-quitting all evaluator processes after 10 seconds if needed…</div>}
    {run.status==="terminated"&&<div className="terminationnotice confirmed"><i/>TERMINATED — evaluator processes have exited and can no longer prompt the model.</div>}
    <div className="progresspanel"><div className="progresshead"><div><small>{historical?"RECORDED PROGRESS":"OVERALL PROGRESS"}</small><strong>{run.completed}<span> / {run.total || "?"}</span></strong></div><b>{fmt(pct)}%</b></div><div className="bar"><i style={{width:`${pct}%`}}/></div><div className="current">{!historical&&<span className="pulse"/>}<b>{historical?"Final state:":"Next:"}</b> {historical ? run.status.toUpperCase() : (run.current ? `${run.current.item_id} · trial ${run.current.trial}` : "Awaiting work or complete")}</div></div>
    {run.config.balatro && <BalatroLive data={run.balatro}/>}
    <div className="dashboardgrid">
      <section className="panel compact"><PanelTitle n="A–I" title="Group progress" desc="Automated scores are provisional until reviewer audit."/>
        <div className="groupprogress">{catalog.sections.map(s => { const x=run.bySection?.[s.id]||{}; return <button className={selectedGroup===s.id?"selected":""} onClick={()=>setSelectedGroup(selectedGroup===s.id?null:s.id)} key={s.id}><span>{s.id}</span><div><b>{s.name}</b><i><em style={{width:`${x.complete ? (x.passed/x.complete*100):0}%`}}/></i></div><strong>{x.complete||0} done</strong><em className="chev">{selectedGroup===s.id?"−":"+"}</em></button>})}</div>
      </section>
      <section className="panel compact"><PanelTitle n="LOG" title="Latest trials" desc="Failed and incomplete attempts remain in evidence."/>
        <div className="triallist">{results.length ? [...results].reverse().map((r,i) => {
          const item=catalog.items.find(x=>x.item_id===r.item_id); return <button key={i} onClick={()=>item&&onItem(item,r)}><span className={r.passed?"pass":"fail"}>{r.passed?"PASS":"FAIL"}</span><b>{r.item_id}</b><span>Trial {r.trial}</span><span>{fmt(r.latency_ms/1000)}s</span><em>→</em></button>
        }) : <div className="empty">Waiting for the first completed trial…</div>}</div>
      </section>
    </div>
    {selectedGroup && (selectedGroup==="J" ? <BalatroLive data={run.balatro} expanded/> : <GroupTrials group={catalog.sections.find(x=>x.id===selectedGroup)} trials={(run.trials||[]).filter(x=>x.item_id?.startsWith(selectedGroup))} catalog={catalog} onItem={onItem}/>)}
    <div className="integrity"><b>⌾ Evidence integrity</b><span>Keys remain outside model context</span><span>Failures are never discarded</span><span>Schedule and seeds are persisted</span><span>Public-dev conclusions are provisional</span></div>
  </>;
}

function BalatroLive({data,expanded=false}) {
  const d=liveBalatro(data)||{rounds:{}}; const a=d.active;
  return <section className={`panel compact jlive ${expanded?"expanded":""}`}>
    <div className="jtitle"><div className="jbadge">J</div><div><span className="eyebrow">LONG-HORIZON GAMEPLAY</span><h2>Balatro qualification</h2><p>Average round reached is the primary long-horizon intelligence signal.</p></div><div className="jrun"><small>CURRENT GAME</small><b>{d.currentRun||0}<span> / {d.planned||0}</span></b></div></div>
    <div className="jmetrics">
      <div><small>ROUND</small><b>{a?.round ?? "—"}</b></div><div><small>CASH</small><b>{a?.cash!=null?`$${a.cash}`:"—"}</b></div>
      <div><small>CURRENT SCORE</small><b>{a?.score ?? "—"}</b></div><div><small>SCORE NEEDED</small><b>{a?.scoreNeeded ?? "—"}</b></div>
      <div><small>STATE</small><b className="statevalue">{a?.state?.replaceAll("_"," ") ?? (d.completed===d.planned&&d.planned?"COMPLETE":"WAITING")}</b></div>
      <div><small>SEED</small><b className="statevalue">{a?.seed ?? "—"}</b></div>
    </div>
    <div className="jfooter"><div><small>COMPLETED</small><b>{d.completed||0} / {d.planned||0}</b></div><div><small>AVERAGE ROUND</small><b>{fmt(d.rounds?.average)}</b></div><div><small>MEDIAN</small><b>{fmt(d.rounds?.median)}</b></div><div><small>25%</small><b>{fmt(d.rounds?.p25)}</b></div><div><small>75%</small><b>{fmt(d.rounds?.p75)}</b></div><div><small>WINS</small><b>{d.wins||0}</b></div></div>
  </section>
}

function GroupTrials({group,trials,catalog,onItem}) {
  return <section className="panel compact grouptrials">
    <div className="grouptrialhead"><div><span className="eyebrow">GROUP {group?.id}</span><h2>{group?.name}</h2><p>{group?.description}</p></div><div className="legend"><span><i className="dot pending"/>Pending</span><span><i className="dot running"/>Running</span><span><i className="dot passed"/>Passed</span><span><i className="dot failed"/>Failed</span></div></div>
    <div className="trialtable">
      <div className="trialtablehead"><span>STATUS</span><span>ITEM</span><span>TRIAL</span><span>RESULT</span><span>LATENCY</span><span/></div>
      {trials.length ? trials.map((t,i)=>{
        const item=catalog.items.find(x=>x.item_id===t.item_id), r=t.result;
        return <button key={`${t.item_id}-${t.trial}-${i}`} onClick={()=>item&&onItem(item,r)}>
          <span><i className={`dot ${t.status}`}/><small>{t.status}</small></span><b>{t.item_id}</b><span>Trial {t.trial}</span>
          <span className={r?(r.passed?"resultpass":"resultfail"):"resultpending"}>{r?(r.passed?"PASS":"FAIL"):"—"}</span>
          <span>{r?`${fmt(r.latency_ms/1000)}s`:"—"}</span><em>→</em>
        </button>
      }):<div className="empty">This group is not part of the selected schedule.</div>}
    </div>
  </section>
}

function Balatro({ data }) {
  const d=liveBalatro(data)||{rounds:{},attempts:[]}; return <>
    <div className="runhero balatrohero"><div><span className="eyebrow">BALATROLLM · GAMEPLAY EVALUATION</span><h1>Round intelligence</h1><p>Long-horizon decisions, legal tool use, recovery, and resource planning.</p></div><div className="roundlive"><small>ACTIVE ROUND</small><strong>{d.active?.round ?? "—"}</strong></div></div>
    <div className="quartiles">
      <Stat label="Average round" value={fmt(d.rounds?.average)} note={`${d.rounds?.count||0} completed attempts`}/>
      <Stat label="Median round" value={fmt(d.rounds?.median)} note="50th percentile"/>
      <Stat label="25% round" value={fmt(d.rounds?.p25)} note="lower quartile"/>
      <Stat label="75% round" value={fmt(d.rounds?.p75)} note="upper quartile"/>
    </div>
    <div className="dashboardgrid">
      <section className="panel compact"><PanelTitle n="RUN" title="Current game" desc="The active partial game is excluded from aggregate statistics."/>
        {d.active ? <div className="gameviz"><div className="biground">{d.active.round}<small>ROUND</small></div><div><small>ANTE</small><b>{d.active.ante ?? "—"}</b></div><div><small>STATE</small><b>{d.active.state ?? "Playing"}</b></div></div> : <div className="empty">No active Balatro game detected.</div>}
      </section>
      <section className="panel compact"><PanelTitle n="Σ" title="Attempt outcomes" desc="Every completed attempt counts; never best-of-N."/>
        <div className="outcomes"><div><small>COMPLETED</small><b>{d.completed||0}</b></div><div><small>WINS</small><b>{d.wins||0}</b></div><div><small>WIN RATE</small><b>{d.completed?fmt(d.wins/d.completed*100)+"%":"—"}</b></div><div><small>HIGHEST ROUND</small><b>{fmt(d.rounds?.max)}</b></div></div>
      </section>
    </div>
    <section className="panel compact attempts"><PanelTitle n="HIST" title="Completed games" desc="Round is read directly from BalatroLLM stats, not inferred from ante."/>
      <div className="attempthead"><span>OUTCOME</span><span>FINAL ROUND</span><span>FINAL ANTE</span><span>MODEL CALLS</span><span>FINISH REASON</span></div>
      {[...(d.attempts||[])].reverse().slice(0,20).map((x,i)=><div className="attemptrow" key={i}><span className={x.run_won?"win":"loss"}>{x.run_won?"WIN":"LOSS"}</span><b>{x.final_round ?? "—"}</b><span>{x.final_ante ?? "—"}</span><span>{x.calls_total ?? "—"}</span><span>{x.finish_reason || "incomplete"}</span></div>)}
    </section>
  </>;
}

function ItemDrawer({ item, result, runId, onClose }) {
  const [tab,setTab]=useState("overview"); const prompt=item.messages?.map(x=>x.content).join("\n\n")||item.initial_message||JSON.stringify(item.turns,null,2);
  const [evidence,setEvidence]=useState(null),[evidenceError,setEvidenceError]=useState("");
  useEffect(()=>{
    setEvidence(null); setEvidenceError("");
    if(result&&runId) api(`/api/runs/${encodeURIComponent(runId)}/trials/${encodeURIComponent(item.item_id)}/${result.trial}`).then(setEvidence).catch(e=>setEvidenceError(e.message));
  },[runId,item.item_id,result?.trial]);
  return <div className="overlay" onClick={onClose}><aside onClick={e=>e.stopPropagation()}>
    <div className="drawerhead"><div><span className="eyebrow">TEST DETAIL</span><h2>{item.item_id} · {item.section}</h2></div><button onClick={onClose}>×</button></div>
    <div className="tabs">{["overview","prompt","response","review key","raw"].map(x=><button className={tab===x?"on":""} onClick={()=>setTab(x)} key={x}>{x}</button>)}</div>
    {tab==="overview"&&<div className="drawerbody"><h3>What this tests</h3><p>{sectionDescriptions[item.section]}</p><h3>How it tests it</h3><p>This {item.type.replaceAll("_"," ")} item is run in a fresh conversation with its specified episode boundaries. The observable answer and tool behavior are graded against a separately held reviewer key.</p><div className="metagrid"><div><small>TYPE</small><b>{item.type}</b></div><div><small>SMOKE TRIALS</small><b>{item.trials_smoke}</b></div><div><small>QUALIFICATION</small><b>{item.trials_qualification}</b></div></div></div>}
    {tab==="prompt"&&<Code title="MODEL-VISIBLE PROMPT" text={prompt}/>}
    {tab==="response"&&<div className="drawerbody responsebody">{evidence?<><div className="responsemeta"><span>{evidence.provider||"Provider"}</span><span>{evidence.returnedModel||"Model"}</span><span>Finish: {evidence.finishReason||"—"}</span></div><h3>Assistant answer</h3><pre className="answertext">{evidence.assistant||"(Empty assistant content)"}</pre>{evidence.reasoning&&<details><summary>Provider-returned reasoning</summary><pre>{evidence.reasoning}</pre></details>}</>:evidenceError?<><div className="keywarning">The response was recorded, but the live controller predates the response-viewer update. It will be available after the run finishes and the dashboard restarts.</div><Code title="RECORDED RESULT" text={result?JSON.stringify(result,null,2):evidenceError}/></>:result?<div className="empty">Loading recorded response…</div>:<div className="empty">This trial has not completed.</div>}</div>}
    {tab==="review key"&&<div className="drawerbody"><div className="keywarning">Reviewer-only. Displayed here for audit; never sent to the evaluated model.</div><Code title="VALIDATOR AND EXPECTED RESULT" text={JSON.stringify(item.key,null,2)}/></div>}
    {tab==="raw"&&<div className="drawerbody"><Code title="SCORED RESULT" text={result?JSON.stringify(result,null,2):"No completed result."}/>{evidence&&<><Code title="RAW REQUEST" text={JSON.stringify(evidence.request,null,2)}/><Code title="RAW RESPONSE" text={JSON.stringify(evidence.response,null,2)}/></>}</div>}
  </aside></div>;
}

function Code({title,text}) { return <div className="codewrap"><small>{title}</small><pre>{text}</pre></div> }
function PanelTitle({n,title,desc}) { return <div className="paneltitle"><span>{n}</span><div><h2>{title}</h2><p>{desc}</p></div></div> }
function Field({label,children}) { return <label className="field"><span>{label}</span>{children}</label> }
function Stat({label,value,note}) { return <div className="stat"><small>{label}</small><strong>{value}</strong><span>{note}</span></div> }
function Status({status="idle"}) { return <span className={`status ${status}`}><i/>{status.toUpperCase()}</span> }

createRoot(document.getElementById("root")).render(<App/>);
