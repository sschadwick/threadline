import json
import tempfile
import unittest
from pathlib import Path
from uuid import uuid4

from threadline.runner import EVAL_SCHEMA, Runner
from threadline.server import Tracker

SESSION = "33333333-3333-4333-8333-333333333333"
MODEL = "claude-fixture-model"


class EvalFixtureRunner(Runner):
    def __init__(self):
        super().__init__()
        self.commands = {"codex": "unused", "claude": "unused"}
        self.calls = []
        self.output = {}

    def execute(self, provider, workspace, brief, schema, **options):
        self.calls.append((provider, workspace, brief, schema, options))
        if provider == "claude":
            return json.dumps({"type": "result", "session_id": SESSION, "structured_output": self.output,
                               "modelUsage": {MODEL: {"inputTokens": 20, "outputTokens": 5}}}).encode()
        return "\n".join(map(json.dumps, (
            {"type": "thread.started", "thread_id": SESSION},
            {"type": "item.completed", "item": {"type": "agent_message", "text": json.dumps(self.output)}},
            {"type": "turn.completed"},
        ))).encode()


class PatternEvalTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.store = self.root / "state.json"
        self.runner = EvalFixtureRunner()
        self.tracker = self.make_tracker()
        project = self.tracker.change("/api/project", {
            "name": "Packaging", "status": "Prototype", "summary": "Original checkpoint",
        })["projects"][0]
        self.project_id = project["id"]
        self.decision = self.tracker.change("/api/decision", {
            "id": self.project_id, "choice": "Keep Docker optional", "rationale": "Native runs work",
            "source": "ADR 42 and smoke test output",
        })["projects"][0]["decisions"][0]
        self.case = self.tracker.change("/api/eval", {
            "id": self.project_id, "decision": self.decision["id"], "task": "Decide how to ship packaging.",
            "name": "Optional Docker",
        })["projects"][0]["evals"][0]
        self.draft = {"project": self.project_id, "eval": self.case["id"], "pattern": "molt-sinai", "provider": "claude"}

    def make_tracker(self):
        return Tracker(self.store, self.root / "codex", self.root / "claude", runner=self.runner)

    def run_eval(self, draft, output):
        self.runner.output = output
        preview = self.tracker.preview(draft)
        request = {**draft, "digest": preview["digest"], "request_id": uuid4().hex}
        with self.tracker.lock:
            snapshot = self.tracker.launch(request)
            self.assertTrue(snapshot["runner"]["running"])
            self.assertEqual(snapshot["outbox"], [])
        self.tracker.worker.join(5)
        self.assertFalse(self.tracker.worker.is_alive())
        return request

    def test_compares_frozen_results_after_restart(self):
        preview = self.tracker.preview(self.draft)
        self.tracker.change("/api/project", {
            "id": self.project_id, "name": "New packaging", "status": "Completed", "summary": "New checkpoint",
        })
        self.tracker.change("/api/decision", {
            "id": self.project_id, "supersedes": self.decision["id"], "choice": "New container policy",
            "rationale": "Different runtime", "source": "New ADR",
        })
        before = self.store.read_bytes()
        self.assertEqual(self.tracker.preview(self.draft), preview)
        self.assertEqual(self.store.read_bytes(), before)
        self.assertFalse(self.runner.calls)
        self.assertIn("Original checkpoint", preview["brief"])
        self.assertIn("MOLT Sinai (revision 1)", preview["brief"])
        self.assertNotIn("New container policy", preview["brief"])
        with self.assertRaisesRegex(ValueError, "enabled"):
            self.tracker.preview({**self.draft, "provider": ""})
        with self.assertRaisesRegex(ValueError, "saved eval"):
            self.tracker.preview({**self.draft, "eval": "missing"})
        with self.assertRaisesRegex(ValueError, "Preview"):
            self.tracker.launch({**self.draft, "pattern": "opus-haiku", "digest": preview["digest"],
                                 "request_id": uuid4().hex})

        output = {"decision": self.decision["id"], "evidence": self.decision["source"]}
        self.run_eval(self.draft, output)
        other = {**self.draft, "pattern": "opus-haiku", "provider": "codex"}
        mismatched = {"decision": "different-revision", "evidence": "Different evidence"}
        request = self.run_eval(other, mismatched)
        state = self.make_tracker().launch(request)
        self.assertEqual(len(self.runner.calls), 2)
        for _, workspace, _, schema, options in self.runner.calls:
            self.assertIsNone(workspace)
            self.assertEqual(schema, EVAL_SCHEMA)
            self.assertEqual(options, {"eval_only": True})
        self.assertEqual(state["outbox"], [])
        self.assertFalse(state["runner"]["running"])
        project = state["projects"][0]
        self.assertEqual(project["summary"], "New checkpoint")
        self.assertEqual(len(project["decisions"]), 2)
        self.assertEqual(project["sessions"], [])
        failed, passed = project["evals"][0]["pattern_runs"]
        self.assertEqual(failed["pattern_title"], "Opus orchestrator, Haiku workers")
        self.assertEqual(failed["result"]["output"], mismatched)
        self.assertEqual([row["passed"] for row in failed["result"]["assertions"]], [False, False])
        self.assertEqual(failed["models"], [])
        self.assertFalse(failed["result"]["passed"])
        self.assertEqual(passed["pattern_revision"], 1)
        self.assertEqual(passed["provider"], "claude")
        self.assertEqual(passed["result"]["output"], output)
        self.assertEqual(passed["models"], [MODEL])
        self.assertIn("Original checkpoint", passed["brief"])
        self.assertEqual(passed["expected_evidence"], self.decision["source"])
        self.assertTrue(passed["result"]["passed"])
        self.assertEqual(self.tracker.runs[0]["review"], {})
        self.assertEqual(self.tracker.overrides, {})

    def test_invalid_provider_output_persists_as_execution_failure(self):
        self.run_eval(self.draft, {"decision": self.decision["id"], "evidence": ["not text"]})
        run = self.make_tracker().snapshot()["projects"][0]["evals"][0]["pattern_runs"][0]
        self.assertEqual(run["status"], "failed")
        self.assertEqual(run["models"], [MODEL])
        self.assertIsNone(run["result"])
        self.assertIn("valid eval result", run["error"])
        self.assertIn("Original checkpoint", run["brief"])

    def test_existing_replay_remains_local(self):
        self.assertNotIn("pattern_runs", self.tracker.projects[0]["evals"][0])
        snapshot = self.make_tracker().change("/api/replay", {"id": self.project_id, "case": self.case["id"]})
        case = snapshot["projects"][0]["evals"][0]
        self.assertEqual(case["runs"], 1)
        self.assertTrue(case["last_result"]["passed"])
        self.assertEqual(case["pattern_runs"], [])
        self.assertFalse(self.runner.calls)
