import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from threadline.server import Tracker

CLAUDE_ID = "22222222-2222-4222-8222-222222222222"


class MoltTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.path = self.root / "state.json"
        claude = self.root / "claude"
        claude.mkdir()
        (claude / "history.jsonl").write_text(json.dumps({
            "display": "Recorded the migration baseline", "project": str(self.root),
            "timestamp": 1794000000000, "sessionId": CLAUDE_ID,
        }) + "\n")
        self.tracker = self.restore()
        self.tracker.snapshot()
        self.session = f"claude:{CLAUDE_ID}"
        self.project = self.tracker.change("/api/project", {
            "name": "Migration", "status": "In progress", "sessions": [self.session],
        })["savedProject"]

    def restore(self):
        return Tracker(self.path, self.root / "codex", self.root / "claude")

    def kickoff(self, task, project=None):
        data = {"project": project or self.project, "pattern": "molt-sinai", "task": task,
                "criteria": "Existing data remains readable."}
        preview = self.tracker.preview(data)
        return {**data, "digest": preview["digest"], "request_id": uuid4().hex}

    def plan(self, **changes):
        return {"baseline": "Current production baseline", "scope": "One migration",
                "target_revision": "v1.0", "risks": "Mixed-version clients",
                "session": self.session, **changes}

    def open(self, kickoff, **plan_changes):
        project = kickoff["project"]
        result = self.tracker.change("/api/molt-case", {
            "project": project, "kickoff": kickoff, "plan": self.plan(**plan_changes),
        })
        cases = next(item["molt_cases"] for item in result["projects"] if item["id"] == project)
        return next(case for case in cases if case["id"] == result["savedMoltCase"])

    def revise(self, case, **changes):
        plan = case["revisions"][-1]
        return self.tracker.change("/api/molt-case", {
            "project": self.project, "case": case["id"], "revision": plan["id"],
            "plan": self.plan(task=plan["task"], criteria=plan["criteria"], **changes),
        })

    def test_open_case_after_preview_and_resume_revised_plan_after_restart(self):
        before = self.path.read_bytes()
        with patch.object(self.tracker.runner, "run") as run:
            kickoff = self.kickoff("Verify baseline")
            self.assertEqual(before, self.path.read_bytes())
            first = self.open(kickoff)
            self.assertEqual(self.open(kickoff)["id"], first["id"])
            second = self.open(self.kickoff("Migrate the store"), predecessors=[first["id"]],
                               session=None, url="https://example.org/baseline", label="Benchmark")
            self.revise(second, baseline="Previous migration failed for one client.",
                        predecessors=[first["id"]], session=None, url="https://example.org/baseline", label="Benchmark")
            run.assert_not_called()

        self.tracker = self.restore()
        self.tracker.snapshot()
        project = self.tracker.snapshot()["projects"][0]
        self.assertEqual(project["id"], self.project)
        self.assertEqual(project["sessions"], [self.session])
        first, current = project["molt_cases"]
        self.assertEqual(first["revisions"][0]["session"], self.session)
        self.assertEqual(current["id"], second["id"])
        self.assertEqual(current["blockers"], [first["id"]])
        self.assertEqual(current["next"], "Wait for Verify baseline")
        old, latest = current["revisions"]
        self.assertEqual(old, second["revisions"][0])
        self.assertNotEqual(old["id"], latest["id"])
        self.assertEqual(latest["artifact"]["label"], "Benchmark")
        self.assertEqual(latest["target_revision"], "v1.0")
        for text in ("Migrate the store", latest["id"], "Plan revision: 2", "Wait for Verify baseline",
                     "Previous migration failed for one client.", "https://example.org/baseline"):
            self.assertIn(text, current["brief"])

        with self.assertRaisesRegex(ValueError, "plan changed"):
            self.revise(second)

    def test_rejects_invalid_reviewed_kickoffs_evidence_and_dependencies_without_saving(self):
        kickoff = self.kickoff("Verify baseline")
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "kickoff changed"):
            self.open({**kickoff, "task": "Different task"})
        with self.assertRaisesRegex(ValueError, "source session or an evidence URL"):
            self.open(kickoff, session=None)
        with self.assertRaisesRegex(ValueError, "session linked to this project"):
            self.open(kickoff, session="other:session")
        with self.assertRaisesRegex(ValueError, "HTTP or HTTPS"):
            self.open(kickoff, url="javascript:alert(1)")
        self.assertEqual(self.path.read_bytes(), before)

        first = self.open(kickoff)
        second = self.open(self.kickoff("Migrate the store"), predecessors=[first["id"]])
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "dependency cycle"):
            self.revise(first, predecessors=[second["id"]])
        with self.assertRaisesRegex(ValueError, "this project"):
            self.revise(first, predecessors=["unknown-case"])
        with self.assertRaisesRegex(ValueError, "distinct predecessor"):
            self.revise(second, predecessors=[first["id"], first["id"]])
        self.assertEqual(self.path.read_bytes(), before)
