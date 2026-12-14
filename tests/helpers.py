from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
SRC_DIR = REPO_ROOT / "src"


def run_git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["git", *args],
        cwd=cwd,
        capture_output=True,
        check=False,
        encoding="utf-8",
        text=True,
    )
    if check and result.returncode != 0:
        raise AssertionError(
            f"git {' '.join(args)} failed in {cwd} with {result.returncode}: {result.stderr}"
        )
    return result


def init_repo(path: Path, branch: str = "main") -> Path:
    path.mkdir(parents=True, exist_ok=True)
    run_git(path, "init", "-b", branch)
    run_git(path, "config", "user.name", "Devflow Test")
    run_git(path, "config", "user.email", "devflow-test@example.com")
    run_git(path, "config", "commit.gpgsign", "false")
    run_git(path, "config", "core.hooksPath", ".git/hooks")
    (path / "README.md").write_text("# fixture repository\n", encoding="utf-8")
    run_git(path, "add", ".")
    run_git(path, "commit", "-m", "initial commit")
    return path


def commit_file(repo: Path, name: str, content: str, message: str) -> str:
    path = repo / name
    path.write_text(content, encoding="utf-8")
    run_git(repo, "add", name)
    run_git(repo, "commit", "-m", message)
    return run_git(repo, "rev-parse", "HEAD").stdout.strip()


def checkout_new_branch(repo: Path, branch: str) -> None:
    run_git(repo, "checkout", "-b", branch)


def write_workflow(repo: Path, workflow_id: str, body: str, suffix: str = ".yaml") -> Path:
    workflows = repo / "workflows"
    workflows.mkdir(parents=True, exist_ok=True)
    path = workflows / f"{workflow_id}{suffix}"
    path.write_text(body, encoding="utf-8")
    return path


SIMPLE_WORKFLOW = """\
event: post-commit
branches:
  ignore:
    - main
    - master
    - "agent/*"
base_branch: auto
prompt: "/code-review commit {commit} on {branch} against {base_branch} ({short_commit})"
"""


def env_without_opencode(env: dict[str, str]) -> dict[str, str]:
    """Return a copy of ``env`` whose PATH contains no ``opencode`` executable."""

    suffixes = ("", ".exe", ".cmd", ".bat", ".com", ".ps1")
    kept: list[str] = []
    for entry in env.get("PATH", "").split(os.pathsep):
        if not entry:
            continue
        directory = Path(entry)
        if any((directory / f"opencode{suffix}").exists() for suffix in suffixes):
            continue
        kept.append(entry)
    stripped = dict(env)
    stripped["PATH"] = os.pathsep.join(kept)
    if shutil.which("git", path=stripped["PATH"]) is None:
        raise AssertionError("stripping opencode also removed git from PATH")
    return stripped


def cli_command(*, use_entrypoint: bool = False) -> list[str]:
    if use_entrypoint:
        name = "devflow.exe" if os.name == "nt" else "devflow"
        executable = Path(sys.executable).with_name(name)
        if not executable.exists():
            raise AssertionError(f"devflow entrypoint not found at {executable}")
        return [str(executable)]
    return [sys.executable, "-m", "devflow"]


def run_devflow(
    repo: Path,
    *args: str,
    env: dict[str, str] | None = None,
    use_entrypoint: bool = False,
    cwd: Path | None = None,
) -> subprocess.CompletedProcess[str]:
    child_env = dict(os.environ if env is None else env)
    child_env["PYTHONPATH"] = os.pathsep.join(
        [str(SRC_DIR), child_env.get("PYTHONPATH", "")]
    ).strip(os.pathsep)
    return subprocess.run(
        [*cli_command(use_entrypoint=use_entrypoint), *args],
        cwd=repo if cwd is None else cwd,
        capture_output=True,
        encoding="utf-8",
        env=child_env,
        text=True,
        timeout=120,
    )


class FakeOpencode:
    """A platform-appropriate fake ``opencode`` executable placed on PATH."""

    def __init__(self, bin_dir: Path, record_path: Path, config_path: Path) -> None:
        self.bin_dir = bin_dir
        self.record_path = record_path
        self.config_path = config_path

    def install(self) -> None:
        self.bin_dir.mkdir(parents=True, exist_ok=True)
        script = self.bin_dir / "fake_opencode.py"
        script.write_text(FAKE_OPENCODE_SCRIPT, encoding="utf-8")
        if os.name == "nt":
            shim = self.bin_dir / "opencode.cmd"
            shim.write_text(
                f'@echo off\r\n"{sys.executable}" "%~dp0fake_opencode.py" %*\r\n',
                encoding="ascii",
            )
        else:
            shim = self.bin_dir / "opencode"
            shim.write_text(
                f'#!/bin/sh\nexec "{sys.executable}" "$(dirname "$0")/fake_opencode.py" "$@"\n',
                encoding="utf-8",
            )
            shim.chmod(0o755)
        self.configure()

    def configure(
        self,
        *,
        stdout: str = "",
        stderr: str = "",
        exit_code: int = 0,
        sleep: float = 0.0,
        delete_in_cwd: list[str] | None = None,
        mkdir_from_run_id: list[str] | None = None,
    ) -> None:
        self.config_path.write_text(
            json.dumps(
                {
                    "exit_code": exit_code,
                    "sleep": sleep,
                    "stderr": stderr,
                    "stdout": stdout,
                    "delete_in_cwd": delete_in_cwd or [],
                    "mkdir_from_run_id": mkdir_from_run_id or [],
                }
            ),
            encoding="utf-8",
        )

    def env(self, base: dict[str, str] | None = None) -> dict[str, str]:
        env = dict(os.environ if base is None else base)
        env.pop("AGENT_RUN", None)
        env["PATH"] = os.pathsep.join([str(self.bin_dir), env.get("PATH", "")])
        env["FAKE_OPENCODE_CONFIG"] = str(self.config_path)
        env["FAKE_OPENCODE_RECORD"] = str(self.record_path)
        return env

    def record(self) -> dict[str, object]:
        return json.loads(self.record_path.read_text(encoding="utf-8"))


def isolated_env(fake_opencode: FakeOpencode, tmp_path: Path) -> tuple[dict[str, str], Path]:
    temp_root = tmp_path / "isolated-temp"
    temp_root.mkdir()
    env = fake_opencode.env()
    for key in ("TEMP", "TMP", "TMPDIR"):
        env[key] = str(temp_root)
    return env, temp_root


FAKE_OPENCODE_SCRIPT = r"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

with open(os.environ["FAKE_OPENCODE_CONFIG"], encoding="utf-8") as handle:
    config = json.load(handle)

head = ""
if Path(".git").exists():
    result = subprocess.run(
        ["git", "rev-parse", "HEAD"], capture_output=True, text=True, check=False
    )
    head = result.stdout.strip()

record = {
    "agent_run": os.environ.get("AGENT_RUN"),
    "argv": sys.argv,
    "cwd": os.getcwd(),
    "git_env": {
        key: value for key, value in os.environ.items() if key.startswith("GIT_")
    },
    "head": head,
}
with open(os.environ["FAKE_OPENCODE_RECORD"], "w", encoding="utf-8") as handle:
    json.dump(record, handle)

for relative in config.get("delete_in_cwd", []):
    target = Path(relative)
    if target.is_dir():
        shutil.rmtree(target)
    else:
        target.unlink(missing_ok=True)

templates = config.get("mkdir_from_run_id", [])
if templates:
    joined = " ".join(sys.argv)
    match = re.search(
        r"[A-Za-z0-9][A-Za-z0-9_-]*-\d{8}T\d{6}Z-[0-9a-f]{7}-[0-9a-f]{4}",
        joined,
    )
    if match is not None:
        run_id = match.group(0)
        for template in templates:
            Path(template.replace("{run_id}", run_id)).mkdir(parents=True, exist_ok=True)

if config.get("sleep"):
    # On Windows the test shim spawns a child process; release the worktree cwd so
    # cleanup can still run when the direct shim process is killed on timeout.
    os.chdir(os.path.abspath(os.sep))
    time.sleep(config["sleep"])
try:
    sys.stdout.write(config.get("stdout", ""))
    sys.stderr.write(config.get("stderr", ""))
except OSError:
    pass
sys.exit(config.get("exit_code", 0))
"""
