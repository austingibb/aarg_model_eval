"""Regression tests for harness identity and comparability bucketing.

A harnessed run measures model *plus* harness. It must never share a bucket with a
direct-endpoint run of the same underlying model, and the direct-endpoint bucket key must
never drift, or historical run identities stop matching.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lmqs


DIRECT = {"backend": "openai_chat", "base_url": "http://127.0.0.1:8080/v1",
          "model": "Qwen3.6-27B-UD-Q4_K_XL.gguf", "profile": "deployment"}
HARNESSED = {"backend": "claude_code", "base_url": "http://127.0.0.1:8080/v1",
             "model": "Qwen3.6-27B-UD-Q4_K_XL.gguf", "profile": "deployment",
             "claude_cli_version": "2.1.219 (Claude Code)",
             "claude_code": {"model": "claude-opus-5", "allowed_tools": ["Read", "Edit", "Bash"],
                             "permission_mode": "dontAsk", "max_turns": 30,
                             "session_mode": "persistent", "use_safe_mode": True}}
REMOTE_INV = {"model_file_sha256": "REMOTE_OR_UNAVAILABLE"}


class BuildIdTests(unittest.TestCase):
    def test_direct_build_id_is_pinned(self):
        """The openai_chat formula is frozen. If this fails, existing run identities broke."""
        self.assertEqual(lmqs.build_id(DIRECT, REMOTE_INV), "Qwen3.6-27B-UD-Q4_K_XL_b92df712eb90")

    def test_direct_build_id_uses_local_sha_when_available(self):
        inv = {"model_file_sha256": "abcdef0123456789" + "0" * 48}
        self.assertEqual(lmqs.build_id(DIRECT, inv), "Qwen3.6-27B-UD-Q4_K_XL_abcdef012345")

    def test_harnessed_build_id_is_namespaced(self):
        got = lmqs.build_id(HARNESSED, REMOTE_INV)
        self.assertTrue(got.startswith("claude-code-2.1.219+claude-opus-5_"), got)

    def test_same_underlying_model_does_not_collide(self):
        """The whole point: harnessed and direct runs must land in different buckets."""
        same = {**HARNESSED, "claude_code": {**HARNESSED["claude_code"],
                                             "model": "Qwen3.6-27B-UD-Q4_K_XL.gguf"}}
        self.assertNotEqual(lmqs.build_id(same, REMOTE_INV), lmqs.build_id(DIRECT, REMOTE_INV))

    def test_harness_config_changes_change_the_bucket(self):
        base = lmqs.build_id(HARNESSED, REMOTE_INV)
        for key, value in (("permission_mode", "acceptEdits"), ("max_turns", 5),
                           ("session_mode", "one_shot"), ("allowed_tools", ["Read"]),
                           ("use_safe_mode", False)):
            cfg = {**HARNESSED, "claude_code": {**HARNESSED["claude_code"], key: value}}
            self.assertNotEqual(lmqs.build_id(cfg, REMOTE_INV), base, f"{key} did not alter the bucket")

    def test_cli_version_changes_the_bucket(self):
        cfg = {**HARNESSED, "claude_cli_version": "2.2.0 (Claude Code)"}
        self.assertNotEqual(lmqs.build_id(cfg, REMOTE_INV), lmqs.build_id(HARNESSED, REMOTE_INV))


class HarnessLabelTests(unittest.TestCase):
    def test_direct_run_is_labelled_too(self):
        self.assertEqual(lmqs.harness_of(DIRECT), {
            "harness": "none", "harness_version": None,
            "comparability_class": "direct_model", "underlying_model": "Qwen3.6-27B-UD-Q4_K_XL.gguf"})

    def test_harnessed_run_reports_underlying_model(self):
        got = lmqs.harness_of(HARNESSED)
        self.assertEqual(got["harness"], "claude_code")
        self.assertEqual(got["comparability_class"], "agentic_harness")
        self.assertEqual(got["underlying_model"], "claude-opus-5")
        self.assertEqual(got["harness_version"], "2.1.219 (Claude Code)")

    def test_missing_backend_defaults_to_direct(self):
        self.assertEqual(lmqs.harness_of({"model": "x"})["comparability_class"], "direct_model")


class ComparabilityGuardTests(unittest.TestCase):
    def test_uniform_direct_rows_pass(self):
        rows = [{"comparability_class": "direct_model"}] * 3
        self.assertEqual(lmqs.check_comparability(rows), "direct_model")

    def test_uniform_harnessed_rows_pass(self):
        rows = [{"comparability_class": "agentic_harness"}] * 3
        self.assertEqual(lmqs.check_comparability(rows), "agentic_harness")

    def test_legacy_rows_without_the_field_still_score(self):
        self.assertEqual(lmqs.check_comparability([{"item_id": "A1"}, {"item_id": "A2"}]), "direct_model")

    def test_legacy_rows_mix_with_direct_rows(self):
        rows = [{"item_id": "A1"}, {"comparability_class": "direct_model"}]
        self.assertEqual(lmqs.check_comparability(rows), "direct_model")

    def test_mixed_classes_are_refused(self):
        rows = [{"comparability_class": "direct_model"}, {"comparability_class": "agentic_harness"}]
        with self.assertRaises(RuntimeError) as ctx:
            lmqs.check_comparability(rows)
        self.assertIn("mixed comparability classes", str(ctx.exception))

    def test_legacy_rows_mixed_with_harnessed_are_refused(self):
        rows = [{"item_id": "A1"}, {"comparability_class": "agentic_harness"}]
        with self.assertRaises(RuntimeError):
            lmqs.check_comparability(rows)

    def test_empty_results_do_not_raise(self):
        self.assertEqual(lmqs.check_comparability([]), "direct_model")


class EngineIdentityTests(unittest.TestCase):
    def test_llama_cpp_reported_when_props_resolve(self):
        inv = {"server_props": {"build_info": "b1234"}, "launch_command": "x"}
        self.assertEqual(lmqs.engine_of(DIRECT, inv)["name"], "llama.cpp")

    def test_remote_endpoint_is_not_claimed_as_llama_cpp(self):
        """Pre-existing bug: every OpenRouter run recorded engine.name == llama.cpp."""
        inv = {"server_props": {"unavailable": "404", "provider": "generic-openai-compatible"},
               "launch_command": "x"}
        self.assertNotIn("llama.cpp", lmqs.engine_of(DIRECT, inv)["name"])

    def test_claude_code_engine(self):
        inv = {"server_props": {"provider": "claude-code-cli"}, "launch_command": "x"}
        got = lmqs.engine_of(HARNESSED, inv)
        self.assertEqual(got["name"], "claude-code")
        self.assertEqual(got["revision"], "2.1.219 (Claude Code)")
        self.assertEqual(got["permission_mode"], "dontAsk")


class BaseRowTests(unittest.TestCase):
    def _row(self, cfg):
        run = Path("runs/x_stage1")
        cfg = {**cfg, "model_build_id": "mb", "profile": "deployment"}
        item = {"item_id": "A1", "section": "A"}
        return lmqs.base_row(run, cfg, item, {"trial": 1}, 12.5)

    def test_every_row_carries_the_bucket(self):
        for cfg, expected in ((DIRECT, "direct_model"), (HARNESSED, "agentic_harness")):
            row = self._row(cfg)
            self.assertEqual(row["comparability_class"], expected)
            self.assertIn("harness", row)
            self.assertIn("underlying_model", row)

    def test_row_still_validates_against_the_frozen_schema(self):
        row = {**self._row(HARNESSED), "passed": True, "score": 1.0,
               "primary_failure": None, "tags": []}
        self.assertEqual(lmqs.validate_result(row), [])


if __name__ == "__main__":
    unittest.main()
