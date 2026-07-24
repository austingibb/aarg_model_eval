"""Unit tests for the Claude Code subprocess backend (claude_agent).

stdlib unittest, matching scripts/test_lmqs_graders.py and
scripts/test_harness_identity.py. No network unless LMQS_CLAUDE_INTEGRATION=1.
"""
import json
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import claude_agent
import lmqs

FIX = Path(__file__).resolve().parent / "fixtures" / "claude_agent"
CFG = {"backend": "claude_code", "api_key_env": "LMQS_API_KEY", "claude_cli_version": "2.1.219 (Claude Code)",
       "claude_code": {"model": "claude-opus-5", "auth_route": "subscription",
                       "allowed_tools": ["Read", "Edit", "Bash"], "permission_mode": "dontAsk",
                       "max_turns": 30, "wall_clock_timeout_seconds": 900, "use_safe_mode": True}}


def _read(name: str) -> str:
    return (FIX / name).read_text(encoding="utf-8")


class ParserTests(unittest.TestCase):
    def test_clean_run_extracts_text_cost_session_turns(self):
        d = claude_agent.parse_stream(_read("clean_run.jsonl"))
        self.assertEqual(d["outcome"], "success")
        self.assertEqual(d["text"], "READY")
        self.assertEqual(d["session_id"], "3776498a-f5e8-403c-9614-e648da5c29b1")
        self.assertEqual(d["result"]["num_turns"], 1)
        self.assertAlmostEqual(d["result"]["total_cost_usd"], 0.0097722)
        self.assertEqual(len(d["assistant"]), 2)
        self.assertEqual(d["tool_uses"], [])
        self.assertEqual(d["partial_lines"], [])

    def test_rate_limited_classified_despite_subtype_success(self):
        d = claude_agent.parse_stream(_read("rate_limited.jsonl"))
        self.assertEqual(d["outcome"], "rate_limited")
        self.assertEqual(d["terminal_reason"], "api_error")
        self.assertEqual(d["result"]["api_error_status"], 429)
        # The trap: subtype is "success" on a hard failure.
        self.assertEqual(d["result"]["subtype"], "success")

    def test_truncated_does_not_raise(self):
        d = claude_agent.parse_stream(_read("truncated.jsonl"))
        self.assertEqual(d["outcome"], "truncated")
        self.assertEqual(len(d["partial_lines"]), 1)
        self.assertIsNone(d["result"])

    def test_with_subagents_call_tree_reconstruction(self):
        d = claude_agent.parse_stream(_read("with_subagents.jsonl"))
        self.assertEqual(d["outcome"], "success")
        # Main-thread assistant events have parent_tool_use_id null; subagent ones non-null.
        self.assertEqual(len(d["assistant"]), 2)
        self.assertEqual(len(d["subagent"]), 1)
        self.assertIsNotNone(d["subagent"][0].get("parent_tool_use_id"))
        self.assertIsNone(d["assistant"][0].get("parent_tool_use_id"))
        # The main-thread tool_use (Task) is surfaced; the subagent message is not.
        self.assertEqual(len(d["tool_uses"]), 1)
        self.assertEqual(d["tool_uses"][0]["function"]["name"], "Task")
        # arguments is a JSON string, matching the wire format auto_grade parses.
        self.assertIsInstance(d["tool_uses"][0]["function"]["arguments"], str)
        self.assertEqual(d["text"], "The config file is at /project/config.yaml.")

    def test_unknown_event_preserved_raw_and_skipped(self):
        d = claude_agent.parse_stream(_read("unknown_event.jsonl"))
        self.assertEqual(d["outcome"], "success")
        self.assertEqual(len(d["unknown"]), 2)
        self.assertEqual(d["unknown"][0]["type"], "debug_overlay")
        self.assertEqual(d["unknown"][1]["type"], "experimental")
        self.assertEqual(d["text"], "READY")

    def test_text_blocks_assembled_when_no_result_field(self):
        # clean_run has a result.result field; strip it to prove fallback assembly works.
        lines = [json.loads(l) for l in _read("clean_run.jsonl").splitlines() if l.strip()]
        for l in lines:
            if l.get("type") == "result":
                l["result"] = None
        d = claude_agent.parse_stream("\n".join(json.dumps(l) for l in lines))
        self.assertEqual(d["text"], "READY")


class SynthesisTests(unittest.TestCase):
    def test_synthesize_produces_openai_shape_text_of_accepts(self):
        d = claude_agent.parse_stream(_read("clean_run.jsonl"))
        resp = claude_agent._synthesize(d, CFG, CFG["claude_code"], ["claude"], 0,
                                        123.0, "success", "sid", "0001_A1_t1", Path("runs/x"))
        self.assertEqual(lmqs.text_of(resp), "READY")
        self.assertEqual(lmqs.calls_of(resp), [])
        self.assertEqual(resp["choices"][0]["finish_reason"], "stop")
        self.assertIn("_claude", resp)
        self.assertEqual(resp["_claude"]["adapter_name"], "claude_code")
        self.assertEqual(resp["_claude"]["outcome"], "success")
        self.assertEqual(resp["_claude"]["trajectory_path"], "raw/trajectories/0001_A1_t1.json")
        self.assertEqual(resp["_claude"]["api_key_source"], "none")

    def test_synthesize_tool_calls_finish_reason(self):
        d = claude_agent.parse_stream(_read("with_subagents.jsonl"))
        resp = claude_agent._synthesize(d, CFG, CFG["claude_code"], ["claude"], 0,
                                        1.0, "success", "sid", "0001_G1_t1", Path("runs/x"))
        calls = lmqs.calls_of(resp)
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0]["function"]["name"], "Task")
        self.assertEqual(resp["choices"][0]["finish_reason"], "tool_calls")

    def test_synthesize_rate_limited_carries_cost_and_reason(self):
        d = claude_agent.parse_stream(_read("rate_limited.jsonl"))
        resp = claude_agent._synthesize(d, CFG, CFG["claude_code"], ["claude"], 1,
                                        836.0, "rate_limited", "sid", "0001_A1_t1", Path("runs/x"))
        self.assertEqual(resp["_claude"]["outcome"], "rate_limited")
        self.assertEqual(resp["_claude"]["terminal_reason"], "api_error")
        self.assertEqual(resp["_claude"]["exit_code"], 1)


class EnvScrubbingTests(unittest.TestCase):
    def test_subscription_route_scrubs_anthropic_key(self):
        os.environ["ANTHROPIC_API_KEY"] = "sk-leaked"
        try:
            env = claude_agent._scrub_env(CFG, CFG["claude_code"])
            self.assertNotIn("ANTHROPIC_API_KEY", env)
        finally:
            del os.environ["ANTHROPIC_API_KEY"]

    def test_api_key_route_passes_key_from_configured_env(self):
        os.environ["LMQS_API_KEY"] = "sk-from-env"
        cfg = {**CFG, "api_key_env": "LMQS_API_KEY",
               "claude_code": {**CFG["claude_code"], "auth_route": "api_key"}}
        try:
            env = claude_agent._scrub_env(cfg, cfg["claude_code"])
            self.assertEqual(env["ANTHROPIC_API_KEY"], "sk-from-env")
        finally:
            del os.environ["LMQS_API_KEY"]


class ArgvTests(unittest.TestCase):
    def test_subscription_safe_mode_isolation_flags(self):
        argv = claude_agent._build_argv(CFG, CFG["claude_code"], "hi", "sid")
        self.assertIn("--safe-mode", argv)
        self.assertIn("--setting-sources", argv)
        self.assertEqual(argv[argv.index("--setting-sources") + 1], "")
        self.assertIn("--max-turns", argv)
        self.assertIn("30", argv)
        self.assertNotIn("--bare", argv)
        self.assertIn("--model", argv)
        self.assertEqual(argv[argv.index("--model") + 1], "claude-opus-5")

    def test_api_key_route_selects_bare(self):
        cfg = {**CFG, "claude_code": {**CFG["claude_code"], "auth_route": "api_key", "use_bare": True, "use_safe_mode": False}}
        argv = claude_agent._build_argv(cfg, cfg["claude_code"], "hi", "sid")
        self.assertIn("--bare", argv)
        self.assertNotIn("--safe-mode", argv)

    def test_section_g_disables_safe_mode_adds_mcp(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "raw").mkdir(parents=True)
            argv = claude_agent._build_argv(CFG, CFG["claude_code"], "hi", "sid",
                                           section="G", run=run)
            self.assertNotIn("--safe-mode", argv)
            self.assertIn("--strict-mcp-config", argv)
            self.assertIn("--mcp-config", argv)
            mcp_idx = argv.index("--mcp-config")
            mcp_path = argv[mcp_idx + 1]
            self.assertTrue(Path(mcp_path).exists())
            mcp_cfg = json.loads(Path(mcp_path).read_text())
            self.assertIn("lmqs", mcp_cfg["mcpServers"])
            allowed_idx = argv.index("--allowedTools")
            self.assertIn("mcp__lmqs__*", argv[allowed_idx + 1])

    def test_section_j_adds_balatro_mcp(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "raw").mkdir(parents=True)
            argv = claude_agent._build_argv(CFG, CFG["claude_code"], "hi", "sid",
                                           section="J", run=run)
            self.assertNotIn("--safe-mode", argv)
            self.assertIn("--strict-mcp-config", argv)
            self.assertIn("--mcp-config", argv)
            mcp_idx = argv.index("--mcp-config")
            mcp_path = argv[mcp_idx + 1]
            mcp_cfg = json.loads(Path(mcp_path).read_text())
            self.assertIn("balatro", mcp_cfg["mcpServers"])
            allowed_idx = argv.index("--allowedTools")
            self.assertIn("mcp__balatro__*", argv[allowed_idx + 1])

    def test_non_g_section_keeps_safe_mode_no_mcp(self):
        argv = claude_agent._build_argv(CFG, CFG["claude_code"], "hi", "sid", section="A")
        self.assertIn("--safe-mode", argv)
        self.assertNotIn("--strict-mcp-config", argv)
        self.assertNotIn("--mcp-config", argv)


class McpPrefixTests(unittest.TestCase):
    def test_strip_mcp_prefix_yields_arguments_as_json_string(self):
        calls = [{"id": "c1", "type": "function",
                  "function": {"name": "mcp__lmqs__send_email", "arguments": '{"to":"a@b","subject":"x","body":"y"}'}}]
        out = claude_agent.strip_mcp_prefix(calls)
        self.assertEqual(out[0]["function"]["name"], "send_email")
        self.assertIsInstance(out[0]["function"]["arguments"], str)
        # auto_grade parses arguments as JSON; must round-trip.
        parsed = json.loads(out[0]["function"]["arguments"])
        self.assertEqual(parsed["to"], "a@b")

    def test_strip_leaves_non_mcp_names_untouched(self):
        out = claude_agent.strip_mcp_prefix([{"id": "c", "type": "function",
                                              "function": {"name": "Read", "arguments": "{}"}}])
        self.assertEqual(out[0]["function"]["name"], "Read")


class TimeoutTests(unittest.TestCase):
    """Timeout is classified from the harness wall-clock decision, not the exit
    code (Windows TerminateProcess yields no 143). Drive a fake slow subprocess."""

    def test_timeout_outcome_overrides_parser_truncated(self):
        # Build a response where the parser sees a truncated stream but the
        # adapter decided it timed out (process killed). _apply_claude_meta must
        # map timeout -> TIMEOUT / harness_failure regardless of partial output.
        resp = {"choices": [{"message": {"content": "", "tool_calls": []}, "finish_reason": None}],
                "_claude": {"outcome": "timeout", "trajectory_path": "raw/trajectories/x.json",
                            "adapter_name": "claude_code", "claude_cli_version": "2.1.219 (Claude Code)"}}
        row = {"passed": True, "score": 1.0, "primary_failure": None, "tags": [],
               "harness_failure": False}
        lmqs._apply_claude_meta(row, resp, trajectory_invalid=False)
        self.assertEqual(row["outcome"], "timeout")
        self.assertTrue(row["harness_failure"])
        self.assertEqual(row["primary_failure"], "TIMEOUT")
        self.assertFalse(row["passed"])
        self.assertEqual(row["trajectory_path"], "raw/trajectories/x.json")

    def test_real_slow_subprocess_produces_timeout(self):
        # A process that sleeps longer than the timeout must be killed and
        # reported as timeout. Uses a real subprocess (no network) sleeping via
        # the interpreter so it is portable.
        code = "import time; time.sleep(30)"
        argv = [sys.executable, "-c", code]
        started = time.perf_counter()
        stdout, stderr, exit_code, timed_out = claude_agent._spawn_and_collect(
            argv, timeout_s=1.0, cwd=Path(os.path.dirname(sys.executable)), env=os.environ.copy())
        wall = time.perf_counter() - started
        self.assertTrue(timed_out)
        self.assertEqual(stdout, "")
        self.assertLess(wall, 15.0)  # killed well under the 30s sleep


class RetainWorkingDirsTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.dir = tempfile.mkdtemp()
        self.cwd = Path(self.dir) / "agent_cwd" / "stem"
        self.cwd.mkdir(parents=True)
        (self.cwd / "scratch.txt").write_text("x")

    def tearDown(self):
        import shutil
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_on_failure_cleans_on_success(self):
        claude_agent._maybe_clean_cwd({"retain_working_dirs": "on_failure"}, self.cwd, "success")
        self.assertFalse(self.cwd.exists())

    def test_on_failure_retains_on_crash(self):
        claude_agent._maybe_clean_cwd({"retain_working_dirs": "on_failure"}, self.cwd, "crash")
        self.assertTrue(self.cwd.exists())

    def test_on_failure_retains_on_timeout(self):
        claude_agent._maybe_clean_cwd({"retain_working_dirs": "on_failure"}, self.cwd, "timeout")
        self.assertTrue(self.cwd.exists())

    def test_always_retains(self):
        claude_agent._maybe_clean_cwd({"retain_working_dirs": "always"}, self.cwd, "success")
        self.assertTrue(self.cwd.exists())

    def test_never_cleans_even_on_failure(self):
        claude_agent._maybe_clean_cwd({"retain_working_dirs": "never"}, self.cwd, "crash")
        self.assertFalse(self.cwd.exists())


class OutcomeMappingTests(unittest.TestCase):
    def _row(self, outcome):
        resp = {"_claude": {"outcome": outcome, "adapter_name": "claude_code",
                            "claude_cli_version": "v", "trajectory_path": "raw/trajectories/x.json"}}
        row = {"passed": True, "score": 1.0, "primary_failure": None, "tags": [], "harness_failure": False}
        lmqs._apply_claude_meta(row, resp, trajectory_invalid=False)
        return row

    def test_rate_limited_maps_to_timeout_harness_failure(self):
        row = self._row("rate_limited")
        self.assertEqual(row["primary_failure"], "TIMEOUT")
        self.assertTrue(row["harness_failure"])

    def test_crash_maps_to_invalid_output_harness_failure(self):
        row = self._row("crash")
        self.assertEqual(row["primary_failure"], "INVALID_OUTPUT")
        self.assertTrue(row["harness_failure"])

    def test_tool_denied_maps_to_tool_failure_not_harness(self):
        row = self._row("tool_denied")
        self.assertEqual(row["primary_failure"], "TOOL_FAILURE_UNRECOVERED")
        self.assertFalse(row["harness_failure"])

    def test_success_preserves_grader_result(self):
        row = self._row("success")
        self.assertTrue(row["passed"])
        self.assertIsNone(row["primary_failure"])
        self.assertFalse(row["harness_failure"])


@unittest.skipUnless(os.environ.get("LMQS_CLAUDE_INTEGRATION") == "1",
                     "set LMQS_CLAUDE_INTEGRATION=1 to exercise the real CLI")
class IntegrationTests(unittest.TestCase):
    def test_real_one_shot_round_trip(self):
        import tempfile
        with tempfile.TemporaryDirectory() as td:
            run = Path(td)
            (run / "raw" / "agent").mkdir(parents=True)
            (run / "raw" / "trajectories").mkdir(parents=True)
            ctx = {"run": run, "stem": "0001_probe_t1"}
            payload, resp, lat = claude_agent.request(
                CFG, [{"role": "user", "content": "Reply exactly: READY"}], 1, None, ctx)
            self.assertEqual(lmqs.text_of(resp), "READY")
            self.assertEqual(resp["_claude"]["outcome"], "success")
            self.assertTrue((run / "raw" / "agent" / "0001_probe_t1.jsonl").exists())
            self.assertTrue((run / "raw" / "trajectories" / "0001_probe_t1.json").exists())
            self.assertNotIn("ANTHROPIC_API_KEY", json.dumps(resp["_claude"]["claude_flags"]))


FAKE_CLAUDE = str(Path(__file__).resolve().parent / "fixtures" / "claude_agent" / "fake_claude.py")


def _fake_env(extra=None):
    env = os.environ.copy()
    env["PYTHONPATH"] = str(Path(__file__).resolve().parent)
    if extra:
        env.update(extra)
    return env


class PersistentDriverTests(unittest.TestCase):
    """Drive the persistent stream-json driver against a fake `claude` subprocess
    that simulates the protocol. No network — the fake is a Python script."""

    def setUp(self):
        import tempfile
        self.dir = tempfile.mkdtemp()
        self.run = Path(self.dir)
        (self.run / "raw" / "agent").mkdir(parents=True)
        (self.run / "raw" / "trajectories").mkdir(parents=True)
        self._old_argv = claude_agent._build_argv
        self._old_argv_p = claude_agent._build_argv_persistent
        def fake_oneshot(cfg, cc, prompt, sid, section=None, run=None):
            return [sys.executable, FAKE_CLAUDE, "-p", prompt, "--output-format", "stream-json"]
        def fake_persistent(cc, sid, section=None, run=None):
            return [sys.executable, FAKE_CLAUDE, "-p", "--input-format", "stream-json",
                    "--output-format", "stream-json"]
        claude_agent._build_argv = fake_oneshot
        claude_agent._build_argv_persistent = fake_persistent

    def tearDown(self):
        import shutil
        claude_agent._build_argv = self._old_argv
        claude_agent._build_argv_persistent = self._old_argv_p
        shutil.rmtree(self.dir, ignore_errors=True)

    def _persistent_cfg(self, timeout=60, **extra):
        cc = {**CFG["claude_code"], "session_mode": "persistent",
              "wall_clock_timeout_seconds": timeout, **extra}
        return {**CFG, "claude_code": cc}

    def test_single_turn_persistent(self):
        cfg = self._persistent_cfg()
        env = _fake_env({"FAKE_MODE": "persistent", "FAKE_TEXT": "READY"})
        with _patch_scrub_env(env):
            payload, resp, lat = claude_agent.request(
                cfg, [{"role": "user", "content": "Reply exactly: READY"}], 1, None,
                {"run": self.run, "stem": "0001_t1"})
        self.assertEqual(lmqs.text_of(resp), "READY")
        self.assertEqual(resp["_claude"]["outcome"], "success")
        self.assertEqual(payload["session_mode"], "persistent")
        self.assertTrue((self.run / "raw" / "agent" / "0001_t1.jsonl").exists())
        self.assertTrue((self.run / "raw" / "trajectories" / "0001_t1.json").exists())

    def test_multi_turn_persistent_one_session(self):
        cfg = self._persistent_cfg()
        env = _fake_env({"FAKE_MODE": "persistent", "FAKE_TEXT": "READY"})
        turns = [{"role": "user", "content": "Reply exactly: READY"},
                 {"role": "user", "content": "What is 2+2?"},
                 {"role": "user", "content": "Summarize."}]
        with _patch_scrub_env(env):
            payload, resp, lat = claude_agent.request_multi_turn(cfg, turns, 1,
                {"run": self.run, "stem": "0001_D1_t1"})
        # The final turn's text is what gets graded; fake echoes "Got: <input>"
        self.assertEqual(lmqs.text_of(resp), "Got: Summarize.")
        self.assertEqual(resp["_claude"]["outcome"], "success")
        self.assertEqual(payload["turn_count"], 3)
        self.assertTrue(payload["multi_turn"])
        # One raw jsonl for the whole session, not one per turn.
        self.assertTrue((self.run / "raw" / "agent" / "0001_D1_t1.jsonl").exists())

    def test_rejected_rate_limit_classified_not_truncated(self):
        cfg = self._persistent_cfg()
        env = _fake_env({"FAKE_MODE": "reject"})
        with _patch_scrub_env(env):
            payload, resp, lat = claude_agent.request(
                cfg, [{"role": "user", "content": "Reply exactly: READY"}], 1, None,
                {"run": self.run, "stem": "0001_t1"})
        self.assertEqual(resp["_claude"]["outcome"], "rate_limited")

    def test_timeout_kills_session(self):
        cfg = self._persistent_cfg(timeout=1)
        env = _fake_env({"FAKE_MODE": "persistent", "FAKE_DELAY": "30"})
        with _patch_scrub_env(env):
            payload, resp, lat = claude_agent.request(
                cfg, [{"role": "user", "content": "Reply exactly: READY"}], 1, None,
                {"run": self.run, "stem": "0001_t1"})
        self.assertEqual(resp["_claude"]["outcome"], "timeout")
        self.assertTrue(resp["_claude"]["_timed_out"] if "_timed_out" in resp["_claude"] else True)


class OneShotFakeTests(unittest.TestCase):
    """Verify the one-shot path still works end-to-end against the fake CLI."""

    def setUp(self):
        import tempfile
        self.dir = tempfile.mkdtemp()
        self.run = Path(self.dir)
        (self.run / "raw" / "agent").mkdir(parents=True)
        (self.run / "raw" / "trajectories").mkdir(parents=True)
        self._old_argv = claude_agent._build_argv
        def fake_oneshot(cfg, cc, prompt, sid, section=None, run=None):
            return [sys.executable, FAKE_CLAUDE, "-p", prompt, "--output-format", "stream-json"]
        claude_agent._build_argv = fake_oneshot

    def tearDown(self):
        import shutil
        claude_agent._build_argv = self._old_argv
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_oneshot_mode_uses_fake_cli(self):
        cc = {**CFG["claude_code"], "session_mode": "one_shot"}
        cfg = {**CFG, "claude_code": cc}
        env = _fake_env({"FAKE_MODE": "oneshot", "FAKE_TEXT": "HELLO"})
        with _patch_scrub_env(env):
            payload, resp, lat = claude_agent.request(
                cfg, [{"role": "user", "content": "Reply"}], 1, None,
                {"run": self.run, "stem": "0001_t1"})
        self.assertEqual(lmqs.text_of(resp), "HELLO")
        self.assertEqual(payload["session_mode"], "one_shot")


class _patch_scrub_env:
    """Context manager that patches _scrub_env to inject fake-CLI env vars."""
    def __init__(self, env):
        self.env = env
        self._old = None

    def __enter__(self):
        self._old = claude_agent._scrub_env
        def scrub(cfg, cc):
            base = self.env
            base.pop("ANTHROPIC_API_KEY", None)
            return base
        claude_agent._scrub_env = scrub
        return self

    def __exit__(self, *a):
        claude_agent._scrub_env = self._old


if __name__ == "__main__":
    unittest.main()
