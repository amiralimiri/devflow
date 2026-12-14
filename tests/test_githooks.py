from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

import pytest
from helpers import REPO_ROOT, run_git

HOOK_BODY = "uv run --quiet devflow hook post-commit || exit 0"


def find_posix_shell() -> str | None:
    shell = shutil.which("sh")
    if shell:
        return shell
    for candidate in (
        Path("C:/Program Files/Git/bin/sh.exe"),
        Path("C:/Program Files/Git/usr/bin/sh.exe"),
    ):
        if candidate.exists():
            return str(candidate)
    return None


def create_fake_uv(directory: Path, body: str) -> None:
    path = directory / "uv"
    path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
    path.chmod(0o755)


def test_post_commit_hook_is_tracked_with_lf_and_executable_mode() -> None:
    hook = REPO_ROOT / ".githooks" / "post-commit"
    raw = hook.read_bytes()
    text = raw.decode("utf-8")
    assert b"\r" not in raw
    assert text.startswith("#!/bin/sh\n")
    assert HOOK_BODY in text.splitlines()

    attributes = (REPO_ROOT / ".gitattributes").read_text(encoding="utf-8")
    assert ".githooks/* text eol=lf" in attributes.splitlines()

    attr_result = run_git(REPO_ROOT, "check-attr", "eol", ".githooks/post-commit")
    assert "eol: lf" in attr_result.stdout

    mode_result = run_git(REPO_ROOT, "ls-files", "-s", ".githooks/post-commit")
    assert mode_result.stdout.startswith("100755 "), mode_result.stdout


def test_post_commit_hook_exits_0_when_uv_is_missing(tmp_path: Path) -> None:
    shell = find_posix_shell()
    if shell is None:
        pytest.skip("POSIX shell is not available")
    hook = REPO_ROOT / ".githooks" / "post-commit"
    empty_bin = tmp_path / "empty-bin"
    empty_bin.mkdir()
    env = {"PATH": str(empty_bin)}

    result = subprocess.run(
        [shell, str(hook)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        text=True,
        check=False,
        timeout=30,
    )

    assert result.returncode == 0


def test_post_commit_hook_exits_0_when_devflow_command_fails(tmp_path: Path) -> None:
    shell = find_posix_shell()
    if shell is None:
        pytest.skip("POSIX shell is not available")
    hook = REPO_ROOT / ".githooks" / "post-commit"
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    create_fake_uv(fake_bin, "exit 42")
    env = {"PATH": os.pathsep.join([str(fake_bin), os.environ.get("PATH", "")])}

    result = subprocess.run(
        [shell, str(hook)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        text=True,
        check=False,
        timeout=30,
    )

    assert result.returncode == 0


def test_post_commit_hook_exits_0_when_uv_succeeds(tmp_path: Path) -> None:
    shell = find_posix_shell()
    if shell is None:
        pytest.skip("POSIX shell is not available")
    hook = REPO_ROOT / ".githooks" / "post-commit"
    fake_bin = tmp_path / "fake-bin"
    fake_bin.mkdir()
    record = tmp_path / "uv-args.txt"
    create_fake_uv(fake_bin, f'printf "%s" "$*" > "{record.as_posix()}"\nexit 0')
    env = {"PATH": os.pathsep.join([str(fake_bin), os.environ.get("PATH", "")])}

    result = subprocess.run(
        [shell, str(hook)],
        cwd=tmp_path,
        env=env,
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        text=True,
        check=False,
        timeout=30,
    )

    assert result.returncode == 0
    assert record.exists()
    assert "run --quiet devflow hook post-commit" in record.read_text(encoding="utf-8")
