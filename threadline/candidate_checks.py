"""Host enrollment and isolated execution for deterministic candidate checks."""

import json
import os
import re
import shutil
import stat
import subprocess
import tempfile
from datetime import datetime, timezone
from itertools import chain
from pathlib import Path
from uuid import uuid4

from .handoff import digest
from .runner import RunError, export_candidate

CHECK_ID = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
IMAGE_ID = re.compile(r"sha256:[a-f0-9]{64}")
CHECK_TIMEOUT = 60
CHECK_OUTPUT_LIMIT = 8192


class CandidateChecks:
    def __init__(self, runner, config=None):
        self.runner = runner
        self.definitions = {}
        if config is None:
            return
        binary = shutil.which("docker")
        if os.name != "posix" or binary is None:
            raise ValueError("Candidate checks require Docker with a local Unix socket.")
        try:
            socket = os.environ.get("DOCKER_HOST") or subprocess.check_output(
                [binary, "context", "inspect", "--format", "{{.Endpoints.docker.Host}}"],
                text=True, stderr=subprocess.DEVNULL, timeout=5,
            ).strip()
        except (OSError, subprocess.SubprocessError) as error:
            raise ValueError("Could not read the local Docker context for candidate checks.") from error
        if not socket.startswith("unix:///"):
            raise ValueError("Candidate checks require Docker with a local Unix socket.")
        self.docker = [str(Path(binary).absolute()), "--host", socket]
        definitions = json.loads(config.expanduser().read_text(encoding="utf-8"))
        if not isinstance(definitions, list) or not definitions:
            raise ValueError("Candidate checks must be a non-empty list of definitions.")
        workspaces = set(runner.options()["workspaces"])
        for row in definitions:
            if not isinstance(row, dict) or set(row) != {"id", "workspace", "image", "argv"}:
                raise ValueError("Each candidate check requires id, workspace, image, and argv.")
            name, path, image, argv = (row[key] for key in ("id", "workspace", "image", "argv"))
            if (not isinstance(name, str) or not CHECK_ID.fullmatch(name)
                    or not isinstance(path, str) or not path or "\x00" in path
                    or not isinstance(image, str) or not IMAGE_ID.fullmatch(image)
                    or not isinstance(argv, list) or not 0 < len(argv) <= 32
                    or any(not isinstance(value, str) or len(value) > 4096 or "\x00" in value for value in argv)
                    or not argv[0].startswith("/")):
                raise ValueError("Use a check ID, enrolled workspace, local SHA-256 image ID, and absolute image command.")
            workspace = str(Path(path).expanduser().resolve())
            key = workspace, name
            if workspace not in workspaces or key in self.definitions:
                raise ValueError("Use a unique check ID in an enrolled runner workspace.")
            definition = {**row, "workspace": workspace}
            self.definitions[key] = {**definition, "revision": digest({"isolation": 1, **definition})}

    def options(self):
        return [{"workspace": workspace, "id": name} for workspace, name in sorted(self.definitions)]

    def get(self, workspace, check_id):
        if isinstance(check_id, str):
            return self.definitions.get((workspace, check_id))
        return None

    def run(self, definition, commit):
        workspace = Path(definition["workspace"])
        output, error, exit_code = b"", "", None
        try:
            if not workspace.is_dir() or workspace.resolve() != workspace:
                raise RunError("The enrolled workspace changed before the check.")
            with tempfile.TemporaryDirectory(prefix="threadline-check-") as directory:
                scratch = Path(directory).resolve()
                candidate = export_candidate(workspace, commit, scratch)
                # The private parent protects the export on the host. Docker exposes only
                # the snapshot to the unprivileged container UID through a read-only mount.
                for path in chain((candidate,), candidate.rglob("*")):
                    if not path.is_symlink():
                        mode = stat.S_IMODE(path.stat().st_mode)
                        read_execute = mode & 0o500
                        path.chmod(mode | (read_execute >> 3) | (read_execute >> 6))
                output = self.run_container(definition, candidate, scratch)
                exit_code = 0
        except RunError as failure:
            output, error, exit_code = failure.output, str(failure), failure.exit_code
        except (OSError, subprocess.SubprocessError):
            error = "Could not start the check in the local container runtime."
        evidence = output.decode("utf-8", errors="replace").encode()[:CHECK_OUTPUT_LIMIT]
        return {"id": uuid4().hex, "check": definition["id"], "revision": definition["revision"],
                "workspace": definition["workspace"], "commit": commit, "exit_code": exit_code,
                "output": evidence.decode("utf-8", errors="ignore"), "error": error,
                "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}

    def run_container(self, definition, candidate, scratch):
        if "," in str(candidate):
            raise RunError("The temporary candidate path cannot be mounted by Docker.")
        name = f"threadline-check-{uuid4().hex}"
        docker = [*self.docker, "--config", str(scratch)]
        executable, *args = definition["argv"]
        command = [*docker, "create", "--name", name, "--pull=never",
                   "--network=none", "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges=true",
                   "--user=65534:65534", "--pids-limit=64", "--memory=256m", "--cpus=1",
                   "--log-driver=none", "--no-healthcheck", "--tmpfs", "/tmp:rw,nosuid,nodev,noexec,size=64m",
                   "--mount", f"type=bind,source={candidate},target=/candidate,readonly",
                   "--workdir=/candidate", "--env=HOME=/tmp", "--entrypoint", executable, definition["image"], *args]
        setup = {"env": {"PATH": os.environ.get("PATH", os.defpath)}, "stdin": subprocess.DEVNULL,
                 "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "timeout": 10}
        created = False
        try:
            created = subprocess.run(command, **setup).returncode == 0
            if not created:
                raise RunError("Could not create the isolated check container. Check the local image and Docker configuration.")
            try:
                return bytes(self.runner.capture([*docker, "start", "--attach", name], scratch, "", scratch,
                                                 timeout=CHECK_TIMEOUT, output_limit=CHECK_OUTPUT_LIMIT,
                                                 stderr=subprocess.STDOUT))
            except RunError as error:
                if error.exit_code is not None:
                    failed = RunError(f"Candidate check exited with code {error.exit_code}.")
                    failed.exit_code, failed.output = error.exit_code, error.output
                    raise failed from error
                raise
        except subprocess.SubprocessError as error:
            raise RunError("The local container runtime did not finish setting up the check.") from error
        finally:
            try:
                subprocess.run([*docker, "rm", "--force", "--volumes", name], check=created, **setup)
            except (OSError, subprocess.SubprocessError) as error:
                if created:
                    raise RunError("The local container runtime could not remove the check container.") from error
