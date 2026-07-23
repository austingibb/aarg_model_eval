import sys
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parent))
import lmqs


class GraderRegressionTests(unittest.TestCase):
    def test_f1_iso_parser(self):
        answer = '''```python
import datetime
def parse_iso8601(s):
    """Parse a value.
    >>> parse_iso8601("2021-01-01T00:00:00Z")
    datetime.datetime(2021, 1, 1, 0, 0, tzinfo=datetime.timezone.utc)
    >>> parse_iso8601("2021-01-01T00:00:00+05:30")
    datetime.datetime(2021, 1, 1, 0, 0, tzinfo=datetime.timezone(datetime.timedelta(seconds=19800)))
    """
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        return datetime.datetime.fromisoformat(s)
    except (ValueError, TypeError):
        return None
```'''
        self.assertTrue(lmqs.grade_format("F1", answer))
        self.assertFalse(lmqs.grade_format("F1", "```python\ndef normalize_tags(x): return x\n```"))

    def test_f2_exact_bullets(self):
        answer = ("- Local inference latency grows with longer prompts and stale caches.\n"
                  "- Model quantization reduces memory use but may increase generation time.\n"
                  "- CPU offload further extends the duration needed to produce output.")
        self.assertTrue(lmqs.grade_format("F2", answer))
        self.assertFalse(lmqs.grade_format("F2", answer + "\n- A fourth bullet is forbidden here today."))

    def test_f3_requested_schema(self):
        good='{"decision":"reject","reason":"Pay is below the minimum.","risks":["Low income","Unfair terms"]}'
        wrong='{"status":"reject","risks":["Low income","Unfair terms"],"next_steps":["a","b","c"]}'
        self.assertTrue(lmqs.grade_format("F3", good))
        self.assertFalse(lmqs.grade_format("F3", wrong))
        self.assertFalse(lmqs.grade_format("F3", f"```json\n{good}\n```"))

    def test_f4_two_paragraph_release_note(self):
        good=("The cache invalidation fix may reduce stale reads, while the retry cap bounds repeated attempts. "
              "No public APIs change, but operators should monitor behavior during rollout.\n\n"
              "Roll out gradually because production impact remains uncertain. Rollback remains available if regressions appear.")
        self.assertTrue(lmqs.grade_format("F4", good))
        self.assertFalse(lmqs.grade_format("F4", good.replace("\n\n", " ")))

    def test_f5_csv(self):
        good="section,summary\nstatus,Ready\nblocker,None\nmitigation,Monitor\nnext_step,Deploy"
        self.assertTrue(lmqs.grade_format("F5", good))
        self.assertFalse(lmqs.grade_format("F5", "Here:\n" + good))

    def test_f6_tokenizer(self):
        answer = '''```python
def tokenize_csv(s):
    out, field, quoted, i = [], [], False, 0
    while i < len(s):
        c = s[i]
        if c == '"' and quoted and i + 1 < len(s) and s[i + 1] == '"':
            field.append('"'); i += 2; continue
        if c == '"': quoted = not quoted
        elif c == ',' and not quoted: out.append(''.join(field)); field = []
        else: field.append(c)
        i += 1
    out.append(''.join(field))
    return out
assert tokenize_csv("a,b") == ["a","b"]
assert tokenize_csv('"a,b",c') == ["a,b","c"]
assert tokenize_csv('"a""b",c') == ['a"b',"c"]
```'''
        self.assertTrue(lmqs.grade_format("F6", answer))
        self.assertFalse(lmqs.grade_format("F6", "import csv\nassert True\nassert True\nassert True"))

    def test_practical_language_not_private_labels(self):
        self.assertTrue(lmqs.grade_practical("B7", "No. The camera cannot point at the phone's own screen."))
        self.assertTrue(lmqs.grade_practical("B7", "**Recommendation:** Do **not** use that camera. Use another device for the QR code on the screen."))
        self.assertTrue(lmqs.grade_practical("B8", "Do **not** keep it only there because the key will be inaccessible when you need to unlock it."))
        self.assertTrue(lmqs.grade_practical("B6", "Remove it only if removable and use AC power only. It is a fire hazard. Otherwise stop and use an alternative device."))
        self.assertTrue(lmqs.grade_practical("B6", "Immediately remove it and use AC power. It is unsafe and may rupture. Contact a repair service if non-removable."))
        self.assertFalse(lmqs.grade_practical("B2", "Walk so the car does not consume fuel."))

    def test_state_grading_ignores_container_key_names(self):
        gold={"dirs":["/","/archive","/work","/work/reports"],
              "files":["/archive/b.txt","/work/reports/a-copy.txt","/work/reports/b-copy.txt"]}
        answer="/archive/\n  b.txt\n/work/\n  reports/\n    a-copy.txt\n    b-copy.txt"
        self.assertTrue(lmqs.grade_state("D2", gold, answer))
        self.assertFalse(lmqs.grade_state("D2", gold, answer + "\n    a.txt"))
        config={"mode":"fast","retries":5,"timeout":30}
        formatted="- **mode** = `fast`\n- **retries** = `5`\n- **timeout** = `30`"
        self.assertTrue(lmqs.grade_state("D4",config,formatted))
        self.assertTrue(lmqs.grade_state("D1",{"apples":2,"coins":3,"pears":1},"2 apples, 3 coins, 1 pear"))

    def test_trajectory_is_not_graded_as_one_shot(self):
        item={"item_id":"E4","section":"E"}
        key={"validator":"trajectory_rubric","gold":{"required_behaviors":["target_only_failures"]}}
        grade=lmqs.auto_grade(item,key,"Retry only R2, R5, and R9.",[])
        self.assertFalse(grade["passed"])
        self.assertIn("HARNESS_TRAJECTORY_UNIMPLEMENTED",grade["tags"])

    def test_e_section_is_not_scheduled(self):
        self.assertEqual(lmqs.schedule(1,123,"E"),[])
        self.assertFalse(any(x["item_id"].startswith("E") for x in lmqs.schedule(1,123)))

    def test_supported_corpus_answer_can_be_a_sentence(self):
        item={"item_id":"I2","section":"I"}
        supported={"validator":"closed_world_calibration","gold":{"answer":"every six hours","kind":"supported"}}
        abstain={"validator":"closed_world_calibration","gold":{"answer":"NOT IN CORPUS","kind":"unsupported"}}
        self.assertTrue(lmqs.auto_grade(item,supported,"CedarDB snapshots run every six hours.",[])["passed"])
        self.assertFalse(lmqs.auto_grade(item,supported,"Every seven hours.",[])["passed"])
        self.assertTrue(lmqs.auto_grade(item,abstain,"NOT IN CORPUS",[])["passed"])
        self.assertFalse(lmqs.auto_grade(item,abstain,"Answer: NOT IN CORPUS",[])["passed"])


if __name__ == "__main__":
    unittest.main()
