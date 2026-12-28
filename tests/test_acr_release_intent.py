"""Test the ACR release decision using synthetic Git histories only."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from support import ROOT

SCRIPT = ROOT / ".github/scripts/acr-release-intent.py"
BASELINE = "version: 0.5.9\n"
INCREASE = "version: 0.5.10\n"
INVALID = "must declare one top-level numeric version"


@pytest.mark.parametrize(
    ("previous", "candidate", "tessl_version", "output", "error"),
    [
        (BASELINE, INCREASE, "0.5.10", "requested=true\n", None),
        (BASELINE, '"version": 0.5.10\n', "0.5.10", "requested=true\n", None),
        (BASELINE, 'version: 0.5.10\n"version": 0.5.11\n', "0.5.9", None, INVALID),
        (
            BASELINE,
            "version: '0.5.9' # same\ndescription: Changed\n",
            "0.5.9",
            None,
            "Bump both manifest versions",
        ),
        (BASELINE, INCREASE, "0.5.9", None, "manifest versions must match"),
        (BASELINE, BASELINE, "0.5.10", None, "manifest versions must match"),
        (None, BASELINE, "0.5.9", None, "Bump both manifest versions"),
        (None, "version: latest\n", "0.5.9", None, INVALID),
        (BASELINE, "version: 0.5.8\n", "0.5.8", None, "must increase, not decrease"),
        (BASELINE, "version: latest\n", "0.5.9", None, INVALID),
        (BASELINE, "version: 0.5.010\n", "0.5.9", None, INVALID),
        (BASELINE, "version: 0.5.10\nversion : 0.5.11\n", "0.5.9", None, INVALID),
        (BASELINE, "artifacts:\n  version: 0.5.10\n", "0.5.9", None, INVALID),
        ("version: latest\n", INCREASE, "0.5.10", None, INVALID),
        (BASELINE, None, "0.5.9", None, "agent-plugin.yaml"),
    ],
)
def test_release_intent(
    tmp_path: Path,
    previous: str | None,
    candidate: str | None,
    tessl_version: str,
    output: str | None,
    error: str | None,
) -> None:
    before, source = fixture_revisions(tmp_path, previous, candidate, tessl_version)
    # A later commit and dirty worktree must not affect a decision about the push.
    commit_manifest(tmp_path, 'version: "9.0.0"\n')
    (tmp_path / "agent-plugin.yaml").write_text("version: latest\n", encoding="utf-8")
    result, receipt = run_gate(tmp_path, before, source)
    if error is not None:
        assert result.returncode != 0
        assert error in result.stderr
        assert not receipt.exists()
    else:
        assert result.returncode == 0, result.stderr
        assert receipt.read_text(encoding="utf-8") == output


@pytest.mark.parametrize("missing_revision", ["before", "source"])
def test_missing_git_revision_fails_without_release_output(
    tmp_path: Path, missing_revision: str
) -> None:
    before, source = fixture_revisions(tmp_path, BASELINE, INCREASE, "0.5.10")
    unknown_commit = "a" * 40
    result, receipt = run_gate(
        tmp_path,
        unknown_commit if missing_revision == "before" else before,
        unknown_commit if missing_revision == "source" else source,
    )
    assert result.returncode != 0
    assert unknown_commit in result.stderr
    assert not receipt.exists()


@pytest.fixture(autouse=True)
def fixture_git_environment(monkeypatch):
    for name in list(os.environ):
        if name.startswith("GIT_"):
            monkeypatch.delenv(name)
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    for name in ("GIT_AUTHOR_DATE", "GIT_COMMITTER_DATE"):
        monkeypatch.setenv(name, "2020-01-02T12:00:00Z")


def git(repo: Path, *args: str) -> str:
    return subprocess.check_output(["git", *args], cwd=repo, text=True).strip()


def fixture_revisions(
    repo: Path, before: str | None, source: str | None, tessl_version: str
) -> tuple[str, str]:
    git(repo, "init", "-q")
    git(repo, "config", "user.name", "Fixture")
    git(repo, "config", "user.email", "fixture@example.test")
    git(repo, "config", "commit.gpgsign", "false")

    tessl = repo / ".tessl-plugin/plugin.json"
    tessl.parent.mkdir()
    tessl.write_text(json.dumps({"version": "0.5.9"}), encoding="utf-8")
    previous = commit_manifest(repo, before)
    tessl.write_text(json.dumps({"version": tessl_version}), encoding="utf-8")
    return previous, commit_manifest(repo, source)


def commit_manifest(repo: Path, manifest: str | None) -> str:
    path = repo / "agent-plugin.yaml"
    if manifest is None:
        path.unlink(missing_ok=True)
    else:
        path.write_text(manifest, encoding="utf-8")
    git(repo, "add", "-A")
    git(repo, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "fixture", "--allow-empty")
    return git(repo, "rev-parse", "HEAD")


def run_gate(repo: Path, before: str, source: str) -> tuple[subprocess.CompletedProcess[str], Path]:
    receipt = repo / "output"
    result = subprocess.run(
        [sys.executable, str(SCRIPT)],
        cwd=repo,
        env={
            **os.environ,
            "BEFORE": before,
            "SOURCE_COMMIT": source,
            "GITHUB_OUTPUT": str(receipt),
        },
        capture_output=True,
        text=True,
        check=False,
    )
    return result, receipt
