import json
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from threadline.history import session
from threadline.runner import RunError, Runner, reported_usage
from threadline.server import Tracker

PRODUCER = "11111111-1111-4111-8111-111111111111"
AUDITOR = "22222222-2222-4222-8222-222222222222"


class AuditRunner(Runner):
    def __init__(self, workspace, commit):
        super().__init__()
        self.workspaces = [str(workspace)]
        self.commands = {"claude": "unused by fixture"}
        self.commit = commit
        self.attempts = []
        self.return_commit = commit
        self.return_verdict = "pass"

    def execute(self, provider, workspace, brief, schema, **options):
        self.attempts.append({"candidate": (workspace / "example.py").read_text(), "git": (workspace / ".git").exists(),
                              "brief": brief, "provider": provider})
        return json.dumps({"type": "result", "session_id": AUDITOR, "usage": {
            "input_tokens": 100, "output_tokens": 20, "cache_read_input_tokens": 5,
        }, "structured_output": {"commit": self.return_commit, "summary": "Reviewed example.py.", "verdict": self.return_verdict}}).encode()


class HandoffTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name).resolve()
        self.workspace = self.root / "workspace"
        self.workspace.mkdir()
        git = ["git", "-C", str(self.workspace), "-c", "user.name=Test", "-c", "user.email=test@example.org"]
        subprocess.run([*git, "init", "-q"], check=True)
        file = self.workspace / "example.py"
        file.write_text("candidate = True\n")
        subprocess.run([*git, "add", "example.py"], check=True)
        subprocess.run([*git, "commit", "-qm", "Candidate"], check=True)
        self.commit = subprocess.check_output([*git, "rev-parse", "HEAD"], text=True).strip()
        file.write_text("candidate = False\n")
        subprocess.run([*git, "commit", "-qam", "Later revision"], check=True)
        self.runner = AuditRunner(self.workspace, self.commit)
        self.row = {**session("codex", PRODUCER, "Private transcript title", str(self.workspace), 1),
                    "workspace": str(self.workspace)}
        self.tracker = self.restore()
        self.project = self.tracker.change("/api/project", {"name": "Example", "status": "In progress",
            "summary": "Unrelated project checkpoint", "sessions": [self.row["key"]]})["savedProject"]
        self.roadmap("save", title="Ship", outcome="Ship securely", criteria="Preserve old inputs")
        milestone = self.snapshot()["roadmap"][0]
        self.milestone = milestone["id"]
        self.roadmap("activate", milestone=self.milestone, revision=milestone["revision"])
        self.roadmap("add item", milestone=self.milestone, revision=self.snapshot()["roadmap"][0]["revision"],
                     title="Review the change", outcome="Supporting old inputs", status="in progress")
        self.item = self.snapshot()["roadmap"][0]["items"][0]["id"]
        self.location = {"milestone": self.milestone, "item": self.item}
        self.draft = {"project": self.project, **self.location, "audit": True}

    def restore(self, check_config=None):
        tracker = Tracker(self.root / "state.json", self.root / "codex", self.root / "claude", runner=self.runner,
                          check_config=check_config)
        tracker.rows, tracker.scanned = [self.row.copy()], 1
        tracker.refresh = lambda: setattr(tracker, "scanned", 1)
        return tracker

    def snapshot(self):
        return self.tracker.snapshot()["projects"][0]

    def work_item(self):
        return self.snapshot()["roadmap"][0]["items"][0]

    def roadmap(self, action, **data):
        return self.tracker.change("/api/roadmap", {"project": self.project, "action": action, **data})

    def candidate(self, **data):
        values = {**self.location, "revision": self.work_item()["revision"], "commit": self.commit,
                  "producer": self.row["key"], "auditor": "claude", "workspace": str(self.workspace),
                  "checks": "Two checks passed", **data}
        return self.roadmap("audit candidate", **values)

    def launch(self, preview):
        request = {**self.draft, "request_id": uuid4().hex, "digest": preview["digest"]}
        with self.tracker.lock:
            self.tracker.launch(request)
        self.tracker.worker.join(5)
        self.assertFalse(self.tracker.worker.is_alive())
        return request

    def test_small_handoff_reads_exact_commit_and_counts_attempts(self):
        self.candidate()
        self.assertEqual(self.snapshot()["next_action"]["kind"], "handoff")
        preview = self.tracker.preview(self.draft)
        self.assertIn("Preserve old inputs", preview["brief"])
        self.assertIn("Two checks passed", preview["brief"])
        self.assertNotIn("Unrelated project checkpoint", preview["brief"])
        self.assertNotIn("Private transcript title", preview["brief"])
        self.assertEqual(self.runner.attempts, [])
        self.runner.return_commit = "a" * 40
        self.launch(preview)
        self.assertEqual(self.work_item()["audit"]["status"], "failed")
        self.runner.return_commit = self.commit
        request = self.launch(preview)
        self.assertEqual(self.runner.attempts[-1]["candidate"], "candidate = True\n")
        self.assertFalse(self.runner.attempts[-1]["git"])
        self.assertEqual(self.work_item()["audit"]["usage"], {"input_tokens": 210, "output_tokens": 40})
        self.tracker.launch(request)
        with self.assertRaisesRegex(ValueError, "already has a completed audit"):
            self.tracker.launch({**request, "request_id": uuid4().hex})
        self.assertEqual(len(self.runner.attempts), 2)
        self.tracker.review({"run": request["request_id"], "proposal": "audit", "action": "accept"})
        self.tracker = self.restore()
        self.assertEqual(self.work_item()["audit"]["status"], "accepted")

    def test_completion_requires_acceptance_of_the_current_audit(self):
        self.candidate()
        item = self.tracker.projects[0]["roadmap"][0]["items"][0]
        item["review"] = {"id": "progress-review", "revision": item["revision"], "citations": []}
        self.tracker.save(self.tracker.projects, self.tracker.overrides)
        self.tracker = self.restore()

        def complete(action="progress", **values):
            self.roadmap(action, **self.location, revision=self.work_item()["revision"], status="done", **values)

        def rejected(action="progress", **values):
            before = self.tracker.path.read_bytes()
            with self.assertRaisesRegex(ValueError, "Accept the current candidate audit"):
                complete(action, **values)
            self.assertEqual(self.tracker.path.read_bytes(), before)
            self.assertEqual(self.work_item()["status"], "in progress")

        rejected("save", title="Review the change", outcome="Supporting old inputs")
        rejected(summary="Manually recorded done")
        rejected("accept", summary="Session reported completion", review="progress-review")

        self.runner.return_commit = "a" * 40
        self.launch(self.tracker.preview(self.draft))
        self.assertEqual(self.work_item()["audit"]["status"], "failed")
        rejected(summary="The runner failed")

        self.runner.return_commit = self.commit
        self.runner.return_verdict = "changes requested"
        self.launch(self.tracker.preview(self.draft))
        self.assertEqual(self.work_item()["audit"]["status"], "changes requested")
        rejected(summary="The auditor requested changes")

        self.candidate(checks="Updated evidence")
        self.runner.return_verdict = "pass"
        request = self.launch(self.tracker.preview(self.draft))
        self.assertEqual(self.work_item()["audit"]["status"], "awaiting acceptance")
        rejected(summary="The auditor passed")
        self.tracker.review({"run": request["request_id"], "proposal": "audit", "action": "accept"})
        rejected("save", title="Review a different change", outcome="Supporting old inputs")

        self.candidate(checks="Different evidence after acceptance")
        rejected(summary="The previous acceptance is stale")
        request = self.launch(self.tracker.preview(self.draft))
        self.tracker.review({"run": request["request_id"], "proposal": "audit", "action": "accept"})
        self.tracker = self.restore()
        complete(summary="Accepted current candidate")
        milestone = self.snapshot()["roadmap"][0]
        self.roadmap("progress", milestone=self.milestone, revision=milestone["revision"],
                     summary="Criteria met", session=self.row["key"], completion=True)
        milestone = self.snapshot()["roadmap"][0]
        self.assertTrue(milestone["ready"])
        self.roadmap("complete", milestone=self.milestone, revision=milestone["revision"])
        self.assertEqual(self.snapshot()["roadmap"][0]["status"], "complete")

    def test_preexisting_done_item_with_unaccepted_audit_remains_done(self):
        self.candidate()
        item = self.tracker.projects[0]["roadmap"][0]["items"][0]
        item["status"] = "done"
        self.tracker.save(self.tracker.projects, self.tracker.overrides)
        self.tracker = self.restore()

        self.roadmap("save", **self.location, revision=self.work_item()["revision"], status="done",
                     title="Review the change", outcome="Supporting old inputs")
        self.assertEqual(self.work_item()["status"], "done")
        self.assertEqual(self.work_item()["audit"]["status"], "ready")

    def test_changed_handoff_invalidates_preview_and_acceptance(self):
        self.candidate()
        first = self.tracker.preview(self.draft)
        run = self.launch(first)["request_id"]
        self.candidate(checks="Different results")
        self.assertEqual(self.work_item()["audit"]["status"], "ready")
        with self.assertRaisesRegex(ValueError, "changed after launch"):
            self.tracker.review({"run": run, "proposal": "audit", "action": "accept"})
        with self.assertRaisesRegex(ValueError, "Preview the kickoff again"):
            self.tracker.launch({**self.draft, "digest": first["digest"], "request_id": uuid4().hex})

    @patch.dict("os.environ", {"DOCKER_HOST": "unix:///docker-test.sock"})
    @patch("threadline.candidate_checks.shutil.which", return_value="/usr/bin/docker")
    def test_required_check_binds_audit_to_the_saved_commit_and_definition(self, _docker):
        config = self.root / "checks.json"
        definition = {"id": "exact", "workspace": str(self.workspace),
                      "image": "sha256:" + "a" * 64, "argv": ["/bin/test"]}
        config.write_text(json.dumps([definition]))
        self.tracker = self.restore(config)
        self.assertEqual(self.tracker.snapshot()["runner"]["checks"],
                         [{"id": "exact", "workspace": str(self.workspace)}])
        with self.assertRaisesRegex(ValueError, "enrolled"):
            self.candidate(required_check="other")
        self.candidate(required_check="exact")
        self.assertEqual(self.work_item()["check"]["status"], "missing")
        self.assertEqual(self.work_item()["audit"]["status"], "check required")
        with self.assertRaisesRegex(ValueError, "required candidate check"):
            self.tracker.preview(self.draft)

        def run(**extra):
            return self.tracker.run_candidate_check({"project": self.project, **self.location,
                                                    "revision": self.work_item()["revision"], **extra})

        def check_snapshot(enrolled, candidate, _scratch):
            self.assertEqual(enrolled["id"], "exact")
            self.assertFalse((candidate / ".git").exists())
            output = (candidate / "example.py").read_bytes()
            if b"False" in output:
                error = RunError("Check failed.")
                error.exit_code, error.output = 17, output
                raise error
            return output

        with self.assertRaisesRegex(ValueError, "saved candidate"):
            run(argv=["/bin/false"])
        with patch.object(self.tracker.checker, "run_container", side_effect=check_snapshot):
            run()
        self.tracker = self.restore(config)
        passed = self.work_item()["check"]
        self.assertEqual(passed["status"], "passed")
        self.assertEqual(passed["result"]["commit"], self.commit)
        self.assertEqual(passed["result"]["exit_code"], 0)
        self.assertEqual(passed["result"]["output"], "candidate = True\n")
        preview = self.tracker.preview(self.draft)
        brief = json.loads(preview["brief"].split("\n", 1)[1])
        self.assertEqual(brief["checks"], "Two checks passed")
        self.assertEqual(brief["verified_runner_check"]["revision"], passed["result"]["revision"])
        request = self.launch(preview)

        definition["argv"].append("updated")
        config.write_text(json.dumps([definition]))
        self.tracker = self.restore(config)
        self.assertEqual(self.work_item()["check"]["status"], "stale")
        with self.assertRaisesRegex(ValueError, "changed after launch"):
            self.tracker.review({"run": request["request_id"], "proposal": "audit", "action": "accept"})
        with patch.object(self.tracker.checker, "run_container", side_effect=check_snapshot):
            run()
            self.assertNotEqual(self.work_item()["check"]["result"]["revision"], passed["result"]["revision"])
            head = subprocess.check_output(["git", "-C", str(self.workspace), "rev-parse", "HEAD"], text=True).strip()
            self.candidate(required_check="exact", commit=head)
            self.assertEqual(self.work_item()["check"]["status"], "stale")
            run()
        failed = self.work_item()["check"]
        self.assertEqual(failed["status"], "failed")
        self.assertEqual(failed["result"]["commit"], head)
        self.assertEqual(failed["result"]["exit_code"], 17)
        self.assertEqual(failed["result"]["output"], "candidate = False\n")
        with self.assertRaisesRegex(ValueError, "required candidate check"):
            self.tracker.preview(self.draft)

    @patch.dict("os.environ", {"DOCKER_HOST": "unix:///docker-test.sock"})
    @patch("threadline.candidate_checks.shutil.which", return_value="/usr/bin/docker")
    def test_timed_out_container_creation_cleans_up_without_starting_a_check(self, _docker):
        config = self.root / "checks.json"
        config.write_text(json.dumps([{"id": "exact", "workspace": str(self.workspace),
                                      "image": "sha256:" + "a" * 64, "argv": ["/bin/true"]}]))
        checker = self.restore(config).checker
        definition = checker.get(str(self.workspace), "exact")
        with (patch("threadline.candidate_checks.subprocess.run",
                    side_effect=[subprocess.TimeoutExpired("docker create", 10), None]) as docker,
              patch.object(self.runner, "capture") as capture):
            with self.assertRaisesRegex(RunError, "setting up"):
                checker.run_container(definition, self.workspace, self.root)
        capture.assert_not_called()
        create, remove = (call.args[0] for call in docker.call_args_list)
        for flag in ("--network=none", "--read-only", "--cap-drop=ALL", "--user=65534:65534", "--pull=never"):
            self.assertIn(flag, create)
        self.assertEqual(remove[-4:-1], ["rm", "--force", "--volumes"])
        self.assertEqual(remove[-1], create[create.index("--name") + 1])

    def test_brief_includes_selected_decision_and_stales_when_superseded(self):
        for choice in ("Preserve JSON keys", "Choose the website heading"):
            self.tracker.change("/api/decision", {"id": self.project, "choice": choice,
                                                 "rationale": "Recorded during the planning session. " * 10,
                                                 "source": "Project decision log"})
        selected = self.snapshot()["decisions"][0]["id"]
        self.candidate(decisions=[selected])
        scoped = self.tracker.preview(self.draft)["brief"]
        kickoff = self.tracker.preview({"project": self.project, "pattern": "producer-auditor",
                                        "task": "Audit the implementation", "criteria": "Preserve old inputs"})["brief"]
        self.assertLess(len(scoped.encode()), len(kickoff.encode()))
        self.assertIn("Preserve JSON keys", scoped)
        self.assertNotIn("Choose the website heading", scoped)
        self.tracker.change("/api/decision", {"id": self.project, "choice": "Rename JSON keys",
                                             "rationale": "New schema", "source": "Project decision log", "supersedes": selected})
        self.assertEqual(self.work_item()["audit"]["status"], "needs update")

    def test_candidate_and_usage_validation(self):
        with self.assertRaisesRegex(ValueError, "full Git commit"):
            self.candidate(commit=self.commit[:8])
        with self.assertRaisesRegex(ValueError, "linked producer session"):
            self.candidate(workspace=str(self.root))
        with self.assertRaisesRegex(RunError, "Could not export the exact candidate commit"):
            self.runner.run({"provider": "claude", "workspace": str(self.workspace), "audit": {"commit": "0" * 40}})
        self.assertEqual(self.runner.attempts, [])
        self.assertEqual(reported_usage("codex", b'{"type":"turn.completed","usage":'
                                        b'{"input_tokens":100,"cached_input_tokens":10,"output_tokens":20}}'),
                         {"input_tokens": 100, "output_tokens": 20})
        self.assertIsNone(reported_usage("claude", b'{"type":"result","usage":{"input_tokens":true}}'))
