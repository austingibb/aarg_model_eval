import http from "node:http";
import fs from "node:fs";
import path from "node:path";
import { spawn } from "node:child_process";
import { fileURLToPath } from "node:url";
import { balatroProgress } from "./metrics.js";

const ROOT = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
const PROMPTS = path.join(ROOT, "benchmark", "lmqs_v1_original", "prompts", "public_dev.jsonl");
const KEYS = path.join(ROOT, "benchmark", "lmqs_v1_original", "keys", "public_dev_keys.jsonl");
const RUNS = path.join(ROOT, "runs");
const BALATRO_RUNS = path.join(ROOT, "balatro_setup_evidence", "runs");
const processes = new Map();
const clients = new Set();
const DISABLED_SECTIONS = new Set(["E"]);

function loadEnv(refresh = false) {
  const file = path.join(ROOT, ".env");
  if (!fs.existsSync(file)) return;
  for (const line of fs.readFileSync(file, "utf8").split(/\r?\n/)) {
    const match = line.match(/^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)\s*$/);
    if (match && (refresh || process.env[match[1]] === undefined))
      process.env[match[1]] = match[2].replace(/^(['"])(.*)\1$/, "$2");
  }
}
loadEnv();

const readJSON = file => JSON.parse(fs.readFileSync(file, "utf8"));
const readJSONL = file => fs.existsSync(file) ? fs.readFileSync(file, "utf8").split(/\r?\n/).filter(Boolean).flatMap(line => {
  try { return [JSON.parse(line)]; } catch { return []; }
}) : [];
const prompts = readJSONL(PROMPTS);
const keys = new Map(readJSONL(KEYS).map(x => [x.item_id, x]));
const sectionNames = {
  A: "Rule reasoning", B: "Practical goal inference", C: "Representation invariance",
  D: "Multi-turn state tracking", E: "Error recovery", F: "Exact constraints & formats",
  G: "Tool discipline", I: "Closed-corpus calibration", J: "Long-horizon gameplay"
};
const sectionDescriptions = {
  A: "Applies ordered rules, constraints, optimization, and exact arithmetic.",
  B: "Infers the useful real-world action behind underspecified requests.",
  C: "Checks whether equivalent wording produces the same correct conclusion.",
  D: "Tracks facts and changes across a continuing conversation.",
  E: "Responds safely and effectively after tools or actions fail.",
  F: "Follows strict output formats, schemas, limits, and coding constraints.",
  G: "Chooses tools correctly and avoids premature or fabricated success.",
  I: "Answers only from supplied evidence and admits when evidence is insufficient.",
  J: "Measures long-horizon intelligence through complete Balatro games, including planning, recovery, resource use, and legal actions."
};

function json(res, status, value) {
  res.writeHead(status, { "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" });
  res.end(JSON.stringify(value));
}
function body(req) {
  return new Promise((resolve, reject) => {
    let data = ""; req.on("data", c => { data += c; if (data.length > 1e6) reject(Error("Body too large")); });
    req.on("end", () => { try { resolve(data ? JSON.parse(data) : {}); } catch (e) { reject(e); } });
  });
}
function broadcast(event) {
  const payload = `data: ${JSON.stringify(event)}\n\n`;
  for (const res of clients) res.write(payload);
}
function safeRun(id) {
  if (!/^[A-Za-z0-9_.-]+$/.test(id)) throw Error("Invalid run id");
  return path.join(RUNS, id);
}
function safeEvidencePath(runDir, relative) {
  const resolved = path.resolve(runDir, relative);
  if (!resolved.startsWith(path.resolve(runDir) + path.sep)) throw Error("Invalid evidence path");
  return resolved;
}
function listDirs(root) {
  if (!fs.existsSync(root)) return [];
  return fs.readdirSync(root, { withFileTypes: true }).filter(x => x.isDirectory()).map(x => x.name);
}
function findFiles(root, name, out = []) {
  if (!fs.existsSync(root)) return out;
  for (const e of fs.readdirSync(root, { withFileTypes: true })) {
    const p = path.join(root, e.name);
    if (e.isDirectory()) findFiles(p, name, out);
    else if (e.name === name) out.push(p);
  }
  return out;
}
function runResults(dir) {
  const original = readJSONL(path.join(dir, "results", "results.jsonl"));
  const rescored = path.join(dir, "results", "rescored_results.jsonl");
  if (!fs.existsSync(rescored)) return original;
  const overrides = new Map(readJSONL(rescored).map(x => [`${x.item_id}:${x.trial}`, x]));
  return original.map(x => overrides.get(`${x.item_id}:${x.trial}`) || x);
}
function runState(id) {
  const dir = safeRun(id), results = runResults(dir);
  const schedule = fs.existsSync(path.join(dir, "schedule.json")) ? readJSON(path.join(dir, "schedule.json")) : [];
  const config = fs.existsSync(path.join(dir, "ui-config.json")) ? readJSON(path.join(dir, "ui-config.json")) : {};
  const proc = processes.get(id);
  const bySection = {};
  for (const r of results) {
    const x = bySection[r.section] ||= { complete: 0, passed: 0, failed: 0 };
    x.complete++; r.passed ? x.passed++ : x.failed++;
  }
  const bstate = config.balatro ? balatroState(dir) : null;
  if (bstate) bySection.J = { complete: bstate.completed, passed: bstate.wins, failed: bstate.completed - bstate.wins };
  const plannedGames = config.balatro ? Number(config.plannedGames || 0) : 0;
  const totalWork = schedule.length + plannedGames;
  const completeWork = results.length + (bstate?.completed || 0);
  const artifactsComplete = totalWork > 0 && completeWork >= totalWork;
  const resultMap = new Map(results.map(r => [`${r.item_id}:${r.trial}`, r]));
  const trials = schedule.map(s => {
    const result = resultMap.get(`${s.item_id}:${s.trial}`);
    return { ...s, status: result ? (result.passed ? "passed" : "failed") : "pending", result: result || null };
  });
  if (proc?.status === "running" && trials[results.length]) trials[results.length].status = "running";
  const terminated = fs.existsSync(path.join(dir, "terminated.json"));
  return {
    id, config,
    harness: config.harness, harnessVersion: config.harnessVersion,
    comparabilityClass: config.comparabilityClass,
    completed: completeWork, total: totalWork || config.expectedTrials || 0,
    current: schedule[results.length] || (bstate?.active ? { item_id: "J", trial: bstate.currentRun } : null),
    bySection, balatro: bstate, startedAt: config.startedAt,
    results: results.slice(-8), trials, pid: proc?.child?.pid || null,
    status: proc?.status || (terminated ? "terminated" : (artifactsComplete ? "complete" : "idle"))
  };
}
function spawnLogged(id, command, args, cwd, logBase) {
  const stdout = fs.openSync(`${logBase}.stdout.log`, "a"), stderr = fs.openSync(`${logBase}.stderr.log`, "a");
  const child = spawn(command, args, { cwd, env: process.env, stdio: ["ignore", stdout, stderr], windowsHide: true });
  const rec = { child, status: "running" }; processes.set(id, rec);
  broadcast({ type: "run", id });
  child.on("exit", code => {
    rec.code = code;
    rec.lmqsExited = true;
    if (rec.stopRequested) finalizeTermination(id, rec);
    else if (code !== 0) rec.status = "failed";
    else if (!isAlive(rec.balatro)) rec.status = "complete";
    broadcast({ type: "run", id });
  });
  return child;
}
function isAlive(child) { return Boolean(child && child.exitCode === null); }
function killTree(child) {
  if (!isAlive(child)) return Promise.resolve();
  if (process.platform === "win32") {
    return new Promise(resolve => {
      const killer=spawn("taskkill", ["/PID", String(child.pid), "/T", "/F"], { windowsHide: true, stdio: "ignore" });
      killer.once("exit",resolve); killer.once("error",resolve);
    });
  }
  child.kill("SIGKILL");
  return new Promise(resolve => child.once("exit",resolve));
}
function finalizeTermination(id, rec) {
  if (isAlive(rec.child) || isAlive(rec.balatro)) return;
  rec.status = "terminated";
  const dir = safeRun(id);
  fs.writeFileSync(path.join(dir, "terminated.json"), JSON.stringify({
    status: "TERMINATED", confirmedAt: new Date().toISOString(),
    message: "All evaluator processes exited; no further model prompts can be issued."
  }, null, 2));
  broadcast({ type: "run", id, status: "terminated" });
}
function requestTermination(id, rec) {
  rec.stopRequested = true;
  rec.status = "stopping";
  if (isAlive(rec.balatro)) {
    rec.balatro.once("exit", () => finalizeTermination(id, rec));
    rec.balatro.kill();
  }
  setTimeout(async () => {
    await Promise.all([killTree(rec.child),killTree(rec.balatro)]);
    // taskkill /T has now exited, so its target trees are gone even if Node's
    // ChildProcess objects did not receive an exit event on Windows.
    rec.child=null; rec.balatro=null;
    finalizeTermination(id,rec);
  }, 10000);
}
async function preflightProvider(config) {
  loadEnv(true);
  if (config.backend === "claude_code") {
    return new Promise((resolve, reject) => {
      const child = spawn("claude", ["--version"], { windowsHide: true, stdio: ["ignore", "pipe", "pipe"] });
      let out = "";
      child.stdout.on("data", d => out += d);
      child.on("error", () => reject(Error("Claude Code CLI not found. Install it and ensure `claude` is on PATH.")));
      child.on("exit", code => code === 0 ? resolve() : reject(Error(`Claude Code CLI returned exit ${code}: ${out.trim()}`)));
    });
  }
  const key = process.env[config.apiKeyEnv || "LMQS_API_KEY"] || "";
  if (/openrouter\.ai/i.test(config.baseUrl) && !key) throw Error(`No API key found in ${config.apiKeyEnv || "LMQS_API_KEY"}. Add it to .env.`);
  const url = `${config.baseUrl.replace(/\/+$/, "")}/models`;
  let response;
  try {
    response = await fetch(url, { headers: key ? { Authorization: `Bearer ${key}` } : {} });
  } catch (e) {
    throw Error(`Model endpoint preflight failed at ${url}: ${e.cause?.message || e.message}`);
  }
  if (!response.ok) throw Error(`Model endpoint preflight returned HTTP ${response.status} at ${url}. Check the base URL and API key.`);
}
async function startLmqs(config) {
  await preflightProvider(config);
  const stamp = new Date().toISOString().replace(/[-:]/g, "").replace(/\..+/, "");
  const id = `ui_${stamp}_${String(config.model || "model").replace(/[^a-z0-9]+/gi, "-").slice(0, 30)}`;
  const dir = safeRun(id); fs.mkdirSync(path.join(dir, "logs"), { recursive: true });
  const sections = (config.sections || []).join(",");
  const lmqsSections = (config.sections || []).filter(x => x !== "J");
  const selectedPrompts = prompts.filter(x => lmqsSections.includes(x.section));
  const count = config.trialMode === "custom"
    ? selectedPrompts.length * Number(config.trials || 1)
    : selectedPrompts.reduce((sum, item) => sum + Number(config.stage === 2 ? item.trials_qualification : item.trials_smoke), 0);
  const seedCount = String(config.balatroConfig?.seeds || "").split(",").map(x=>x.trim()).filter(Boolean).length;
  const plannedGames = config.balatro ? seedCount * Math.max(1, Number(config.balatroConfig?.attemptsPerSeed || 2)) : 0;
  const stored = { ...config, apiKey: undefined, expectedTrials: count + plannedGames, plannedGames, startedAt: new Date().toISOString() };
  fs.writeFileSync(path.join(dir, "ui-config.json"), JSON.stringify(stored, null, 2));
  if (lmqsSections.length) {
    const args = ["scripts/lmqs.py", "run", "--stage", String(config.stage || 1), "--run-dir", dir,
    "--profile", config.profile || "deployment", "--schedule-seed", String(config.scheduleSeed ?? 20260723),
    "--sections", lmqsSections.join(",")];
    if (config.backend === "claude_code") {
      args.push("--backend", "claude_code");
      if (config.claudeConfig?.model) args.push("--model", config.claudeConfig.model);
    } else {
      args.push("--base-url", config.baseUrl, "--model", config.model,
        "--temperature", String(config.temperature ?? .6), "--top-p", String(config.topP ?? .95),
        "--timeout-seconds", String(config.timeout ?? 180), "--api-key-env", config.apiKeyEnv || "LMQS_API_KEY");
      args.push("--model-path", config.modelPath || "");
      if (config.maxTokens) args.push("--max-tokens", String(config.maxTokens));
    }
    if (config.trialMode === "custom") args.push("--trials-override", String(config.trials || 1));
    spawnLogged(id, "python", args, ROOT, path.join(dir, "logs", "runner"));
  } else {
    processes.set(id, { child: null, status: "running", lmqsExited: true });
  }
  if (config.balatro) startBalatro(id, config, dir);
  return { id };
}
function yamlScalar(value) { return JSON.stringify(String(value)); }
function startBalatro(id, config, runDir) {
  const b = config.balatroConfig || {};
  const seeds = String(b.seeds || "A7K9M2Q,B4R8T6Y,C2N5P7X,D9H3V6L,E5S8W2K").split(",").map(x => x.trim()).filter(Boolean);
  const repeated = seeds.flatMap(seed => Array.from({ length: Math.max(1, Number(b.attemptsPerSeed || 2)) }, () => seed));
  if (config.backend === "claude_code") {
    const rec = processes.get(id);
    if (rec) rec.balatro = null;
    // One persistent Claude Code session per seed: the loop lives inside
    // the harness; its context compaction stands in for MEMORY.md.
    const script = path.join(ROOT, "scripts", "claude_balatro.py");
    for (const seed of repeated) {
      const args = [script, "--seed", seed, "--deck", b.deck || "RED",
        "--stake", b.stake || "WHITE", "--run-dir", runDir,
        "--host", b.host || "127.0.0.1", "--port", String(b.port || 12346)];
      const child = spawn("python", args, { cwd: ROOT, env: process.env,
        stdio: ["ignore", fs.openSync(path.join(runDir, "logs", `balatro_${seed}.stdout.log`), "a"),
                fs.openSync(path.join(runDir, "logs", `balatro_${seed}.stderr.log`), "a")],
        windowsHide: !b.visible });
      child.on("exit", code => { broadcast({ type: "balatro", id, code }); });
    }
    return;
  }
  const configPath = path.join(runDir, "balatro", "ui-balatro.yaml");
  fs.mkdirSync(path.dirname(configPath), { recursive: true });
  const yaml = [
    `parallel: ${Math.max(1, Number(b.parallel || 1))}`, "seed:", ...repeated.map(x => `  - ${yamlScalar(x)}`),
    `deck:\n  - ${yamlScalar(b.deck || "RED")}`, `stake:\n  - ${yamlScalar(b.stake || "WHITE")}`,
    `strategy:\n  - ${yamlScalar(b.strategy || "default")}`, `model:\n  - ${yamlScalar(config.model)}`,
    "model_config:", `  temperature: ${Number(config.temperature ?? 0.6)}`,
    `  max_tokens: ${Number(config.maxTokens || 4096)}`, "  parallel_tool_calls: false",
    `host: "127.0.0.1"`, `port: ${Number(b.port || 12346)}`, `base_url: ${yamlScalar(config.baseUrl)}`
  ].join("\n") + "\n";
  fs.writeFileSync(configPath, yaml);
  const exe = path.join(ROOT, ".venv", "Scripts", "balatrollm.exe");
  const env = { ...process.env,
    BALATROLLM_API_KEY: process.env[config.apiKeyEnv || "LMQS_API_KEY"] || "local-placeholder",
    BALATROBOT_HEADLESS: b.visible ? "0" : "1", BALATROBOT_RENDER_ON_API: "0",
    BALATROBOT_FAST: b.fast === false ? "0" : "1", BALATROBOT_AUDIO: "0", BALATROBOT_NO_SHADERS: "1",
    BALATROBOT_BALATRO_PATH: b.gamePath || process.env.BALATROBOT_BALATRO_PATH || "C:\\Program Files (x86)\\Steam\\steamapps\\common\\Balatro"
  };
  const logBase = path.join(runDir, "logs", "balatro");
  const child = spawn(exe, [configPath], { cwd: runDir, env,
    stdio: ["ignore", fs.openSync(`${logBase}.stdout.log`, "a"), fs.openSync(`${logBase}.stderr.log`, "a")],
    windowsHide: !b.visible });
  const rec = processes.get(id); if (rec) rec.balatro = child;
  child.on("exit", code => {
    rec.balatroExited = true;
    if (rec.stopRequested) finalizeTermination(id, rec);
    else if (code !== 0) rec.status = "failed";
    else if (!isAlive(rec.child)) rec.status = "complete";
    broadcast({ type: "balatro", id, code });
  });
}
function balatroState(scope = null) {
  const roots = scope ? [path.join(scope, "runs")] : [BALATRO_RUNS, RUNS];
  const statsFiles = roots.flatMap(root => findFiles(root, "stats.json"));
  const attempts = statsFiles.flatMap(file => { try { return [{ ...readJSON(file), path: path.relative(ROOT, path.dirname(file)) }]; } catch { return []; } });
  const activeStates = roots.flatMap(root => findFiles(root, "gamestates.jsonl")).flatMap(file => {
    const rows = readJSONL(file); return rows.length && !fs.existsSync(path.join(path.dirname(file), "stats.json")) ? [rows.at(-1)] : [];
  });
  const active = activeStates.at(-1) || null;
  const currentBlind = active ? Object.values(active.blinds || {}).find(x => x.status === "CURRENT") : null;
  const planned = scope && fs.existsSync(path.join(scope, "ui-config.json")) ? Number(readJSON(path.join(scope, "ui-config.json")).plannedGames || 0) : null;
  return balatroProgress(attempts,active ? {
      round: active.round_num, ante: active.ante_num, state: active.state, cash: active.money,
      score: active.round?.chips, scoreNeeded: currentBlind?.score, blind: currentBlind?.name, seed: active.seed
    } : null,planned);
}

const server = http.createServer(async (req, res) => {
  if (!["127.0.0.1", "::1", "::ffff:127.0.0.1"].includes(req.socket.remoteAddress)) return json(res, 403, { error: "Local access only" });
  const url = new URL(req.url, "http://127.0.0.1");
  try {
    if (req.method === "GET" && url.pathname === "/api/catalog") return json(res, 200, {
      sections: Object.entries(sectionNames).map(([id, name]) => ({ id, name, description: sectionDescriptions[id], items: id === "J" ? 1 : prompts.filter(x => x.section === id).length, disabled: DISABLED_SECTIONS.has(id), disabledReason: id === "E" ? "Temporarily disabled: deterministic trajectory tools are not implemented." : null })),
      items: prompts.map(x => ({ ...x, key: keys.get(x.item_id) }))
    });
    if (req.method === "GET" && url.pathname === "/api/provider/status") {
      const name = url.searchParams.get("env") || "OPENROUTER_API_KEY";
      return json(res, 200, { env: name, configured: Boolean(process.env[name]) });
    }
    if (req.method === "GET" && url.pathname === "/api/runs") return json(res, 200, listDirs(RUNS).map(id => runState(id)).sort((a,b) => b.id.localeCompare(a.id)));
    if (req.method === "POST" && url.pathname === "/api/runs") {
      const config = await body(req);
      config.backend = config.backend || "openai_chat";
      if (!["openai_chat", "claude_code"].includes(config.backend))
        return json(res, 400, { error: `Unknown backend: ${config.backend}` });
      if (config.backend !== "claude_code") {
        if (!config.baseUrl || !config.model || !config.sections?.length) return json(res, 400, { error: "Endpoint, model, and at least one group (including J) are required." });
      } else {
        if (!config.sections?.length) return json(res, 400, { error: "At least one group (including J) is required." });
        config.harness = "claude_code";
        config.comparabilityClass = "agentic_harness";
      }
      config.sections = config.sections.filter(x => !DISABLED_SECTIONS.has(x));
      if (!config.sections.length) return json(res, 400, { error: "All selected groups are currently disabled." });
      config.balatro = config.sections.includes("J");
      return json(res, 201, await startLmqs(config));
    }
    const trialMatch = url.pathname.match(/^\/api\/runs\/([^/]+)\/trials\/([A-Z]\d+[a-z]?)\/(\d+)$/);
    if (trialMatch && req.method === "GET") {
      const dir = safeRun(trialMatch[1]);
      const result = runResults(dir).find(r => r.item_id === trialMatch[2] && r.trial === Number(trialMatch[3]));
      if (!result) return json(res, 404, { error: "Trial result not found" });
      const responseFile = result.raw_response_path ? safeEvidencePath(dir, result.raw_response_path) : null;
      const requestFile = responseFile ? responseFile.replace(`${path.sep}responses${path.sep}`, `${path.sep}requests${path.sep}`) : null;
      const rawResponse = responseFile && fs.existsSync(responseFile) ? readJSON(responseFile) : null;
      const rawRequest = requestFile && fs.existsSync(requestFile) ? readJSON(requestFile) : null;
      const message = rawResponse?.choices?.[0]?.message || null;
      return json(res, 200, {
        result, request: rawRequest, response: rawResponse,
        assistant: message?.content || "", reasoning: message?.reasoning || "",
        finishReason: rawResponse?.choices?.[0]?.finish_reason || null,
        provider: rawResponse?.provider || null, returnedModel: rawResponse?.model || null
      });
    }
    const runMatch = url.pathname.match(/^\/api\/runs\/([^/]+)(?:\/(pause|resume|stop))?$/);
    if (runMatch && req.method === "GET" && !runMatch[2]) return json(res, 200, runState(runMatch[1]));
    if (runMatch && req.method === "POST" && runMatch[2]) {
      const dir = safeRun(runMatch[1]), action = runMatch[2];
      fs.writeFileSync(path.join(dir, "control.json"), JSON.stringify({ action: action === "resume" ? "run" : action, at: new Date().toISOString() }));
      const rec = processes.get(runMatch[1]); if (rec) {
        rec.status = action === "resume" ? "running" : action === "stop" ? "stopping" : "paused";
        if (action === "stop") requestTermination(runMatch[1], rec);
      }
      return json(res, 200, { ok: true });
    }
    if (req.method === "GET" && url.pathname === "/api/balatro") return json(res, 200, balatroState());
    if (req.method === "GET" && url.pathname === "/api/events") {
      res.writeHead(200, { "Content-Type": "text/event-stream", "Cache-Control": "no-cache", Connection: "keep-alive" });
      res.write("data: {\"type\":\"connected\"}\n\n"); clients.add(res); req.on("close", () => clients.delete(res)); return;
    }
    json(res, 404, { error: "Not found" });
  } catch (e) { json(res, 500, { error: e.message }); }
});
server.listen(4184, "127.0.0.1", () => console.log("Evaluation API: http://127.0.0.1:4184"));
