from __future__ import annotations

from pathlib import Path

import pytest
from helpers import FakeOpencode, init_repo, run_git


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    return init_repo(tmp_path / "repo")


@pytest.fixture
def feature_repo(repo: Path) -> Path:
    run_git(repo, "checkout", "-b", "feature/one")
    return repo


@pytest.fixture
def fake_opencode(tmp_path: Path) -> FakeOpencode:
    fake = FakeOpencode(
        bin_dir=tmp_path / "fake-bin",
        record_path=tmp_path / "opencode-record.json",
        config_path=tmp_path / "opencode-config.json",
    )
    fake.install()
    return fake
