#!/usr/bin/env python3
"""Verification harness for R13-T001 (git-squash).

Runs the native Bats tests for git-squash and executes isolated CLI checks
in a temporary Git repository with commits A/B/C, branches main/topic, and a
local bare remote, with this checkout's bin/ prepended to PATH.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]
WORK_DIR = Path(__file__).resolve().parent
RESULTS_PATH = WORK_DIR / "results.json"


def run_cmd(
    args: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    stdin_input: str | None = None,
) -> subprocess.CompletedProcess[str]:
    """Run a command and capture stdout, stderr, and exit code."""
    return subprocess.run(
        args,
        cwd=str(cwd),
        env=env,
        input=stdin_input,
        text=True,
        capture_output=True,
        check=False,
    )


def get_tool_versions(env: dict[str, str]) -> dict[str, str]:
    """Collect versions of git, bash, bats, and python3."""
    versions: dict[str, str] = {"python3": sys.version.split()[0]}
    for tool, cmd in (
        ("git", ["git", "--version"]),
        ("bash", ["bash", "--version"]),
        ("bats", ["bats", "--version"]),
    ):
        res = run_cmd(cmd, cwd=REPO_ROOT, env=env)
        first_line = (res.stdout or res.stderr).splitlines()[0] if (res.stdout or res.stderr) else ""
        versions[tool] = first_line.strip() if res.returncode == 0 else f"unavailable (exit {res.returncode})"
    return versions


def repo_state(repo_dir: Path, env: dict[str, str]) -> dict[str, object]:
    """Capture relevant repository state (branch, HEAD, commit count, status)."""
    branch = run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_dir, env=env).stdout.strip()
    head = run_cmd(["git", "rev-parse", "--short", "HEAD"], cwd=repo_dir, env=env).stdout.strip()
    count_str = run_cmd(["git", "rev-list", "--count", "HEAD"], cwd=repo_dir, env=env).stdout.strip()
    subject = run_cmd(["git", "log", "-1", "--format=%s"], cwd=repo_dir, env=env).stdout.strip()
    status = run_cmd(["git", "status", "--short"], cwd=repo_dir, env=env).stdout.strip()
    return {
        "branch": branch,
        "head": head,
        "commit_count": int(count_str),
        "head_subject": subject,
        "status": status,
    }


def setup_temp_repo(base_dir: Path, env: dict[str, str]) -> Path:
    """Create a temporary Git repo with a local bare remote, main/topic, and commits A/B/C."""
    remote_dir = base_dir / "remote.git"
    repo_dir = base_dir / "repo"

    assert run_cmd(["git", "init", "--bare", "--initial-branch", "main", str(remote_dir)], cwd=base_dir, env=env).returncode == 0
    assert run_cmd(["git", "init", "--initial-branch", "main", str(repo_dir)], cwd=base_dir, env=env).returncode == 0
    assert run_cmd(["git", "config", "user.name", "Test User"], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "config", "user.email", "test@example.com"], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "remote", "add", "origin", str(remote_dir)], cwd=repo_dir, env=env).returncode == 0

    (repo_dir / "file.txt").write_text("A\n", encoding="utf-8")
    assert run_cmd(["git", "add", "file.txt"], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "commit", "-m", "Commit A"], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "push", "-u", "origin", "main"], cwd=repo_dir, env=env).returncode == 0

    assert run_cmd(["git", "checkout", "-b", "topic"], cwd=repo_dir, env=env).returncode == 0
    (repo_dir / "file.txt").write_text("A\nB\n", encoding="utf-8")
    assert run_cmd(["git", "commit", "-am", "Commit B"], cwd=repo_dir, env=env).returncode == 0
    (repo_dir / "file.txt").write_text("A\nB\nC\n", encoding="utf-8")
    assert run_cmd(["git", "commit", "-am", "Commit C"], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "push", "-u", "origin", "topic"], cwd=repo_dir, env=env).returncode == 0

    return repo_dir


def run_bats_suite(env: dict[str, str]) -> dict[str, object]:
    """Run tests/git-squash.bats and verify all test cases pass."""
    args = ["bats", str(REPO_ROOT / "tests" / "git-squash.bats")]
    res = run_cmd(args, cwd=REPO_ROOT, env=env)
    ok_lines = [line for line in res.stdout.splitlines() if re.match(r"^ok \d+ ", line)]
    not_ok_lines = [line for line in res.stdout.splitlines() if re.match(r"^not ok \d+ ", line)]

    passed = res.returncode == 0 and len(ok_lines) > 0 and len(not_ok_lines) == 0
    return {
        "name": "bats tests/git-squash.bats",
        "kind": "native_bats",
        "args": args,
        "expected": {"exit_code": 0, "min_cases": 1, "failed_cases": 0},
        "actual": {
            "exit_code": res.returncode,
            "passed_cases": len(ok_lines),
            "failed_cases": len(not_ok_lines),
            "ok_lines": ok_lines,
            "stderr": res.stderr.strip(),
        },
        "passed": passed,
    }


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="r13-t001-") as tmp:
        tmp_path = Path(tmp)
        env = os.environ.copy()
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        env["GIT_CONFIG_GLOBAL"] = str(tmp_path / "gitconfig")
        env["PATH"] = f"{REPO_ROOT / 'bin'}:{env.get('PATH', '')}"

        versions = get_tool_versions(env)
        cases: list[dict[str, object]] = []

        # 1. Native Bats suite
        bats_result = run_bats_suite(env)
        cases.append(bats_result)

        # 2. CLI Case: ordinary success --squash-msg on branch topic from main
        (tmp_path / "case1").mkdir()
        repo1 = setup_temp_repo(tmp_path / "case1", env)
        assert run_cmd(["git", "checkout", "main"], cwd=repo1, env=env).returncode == 0
        before1 = repo_state(repo1, env)
        args1 = ["git", "squash", "--squash-msg", "topic"]
        res1 = run_cmd(args1, cwd=repo1, env=env)
        after1 = repo_state(repo1, env)
        body1 = run_cmd(["git", "log", "-1", "--format=%B"], cwd=repo1, env=env).stdout
        ok1 = (
            res1.returncode == 0
            and before1["commit_count"] == 1
            and after1["commit_count"] == 2
            and "Commit B" in body1
            and "Commit C" in body1
            and after1["status"] == ""
        )
        cases.append({
            "name": "squash branch topic with --squash-msg",
            "kind": "success",
            "args": args1,
            "before_state": before1,
            "after_state": after1,
            "expected": {"exit_code": 0, "commit_count": 2, "body_contains": ["Commit B", "Commit C"]},
            "actual": {"exit_code": res1.returncode, "stdout": res1.stdout.strip(), "stderr": res1.stderr.strip(), "body": body1.strip()},
            "passed": ok1,
        })

        # 3. CLI Case: ordinary success squashing current branch HEAD~2 with explicit message
        (tmp_path / "case2").mkdir()
        repo2 = setup_temp_repo(tmp_path / "case2", env)
        before2 = repo_state(repo2, env)
        args2 = ["git", "squash", "HEAD~2", "Squashed B and C"]
        res2 = run_cmd(args2, cwd=repo2, env=env)
        after2 = repo_state(repo2, env)
        ok2 = (
            res2.returncode == 0
            and before2["commit_count"] == 3
            and after2["commit_count"] == 2
            and after2["head_subject"] == "Squashed B and C"
            and after2["status"] == ""
        )
        cases.append({
            "name": "squash current branch HEAD~2 with explicit message",
            "kind": "success",
            "args": args2,
            "before_state": before2,
            "after_state": after2,
            "expected": {"exit_code": 0, "commit_count": 2, "head_subject": "Squashed B and C"},
            "actual": {"exit_code": res2.returncode, "stdout": res2.stdout.strip(), "stderr": res2.stderr.strip()},
            "passed": ok2,
        })

        # 4. CLI Case: missing argument (empty/missing-state)
        (tmp_path / "case3").mkdir()
        repo3 = setup_temp_repo(tmp_path / "case3", env)
        before3 = repo_state(repo3, env)
        args3 = ["git", "squash"]
        res3 = run_cmd(args3, cwd=repo3, env=env)
        after3 = repo_state(repo3, env)
        ok3 = (
            res3.returncode == 1
            and "Source branch or commit reference required." in res3.stderr
            and after3 == before3
        )
        cases.append({
            "name": "missing source branch or commit reference",
            "kind": "failure",
            "args": args3,
            "before_state": before3,
            "after_state": after3,
            "expected": {"exit_code": 1, "stderr_contains": "Source branch or commit reference required.", "state_unchanged": True},
            "actual": {"exit_code": res3.returncode, "stdout": res3.stdout.strip(), "stderr": res3.stderr.strip()},
            "passed": ok3,
        })

        # 5. CLI Case: conflicting --squash-msg and explicit message
        before4 = repo_state(repo3, env)
        args4 = ["git", "squash", "--squash-msg", "topic", "explicit"]
        res4 = run_cmd(args4, cwd=repo3, env=env)
        after4 = repo_state(repo3, env)
        ok4 = (
            res4.returncode == 1
            and "When commit message is given, --squash-msg is not allowed." in res4.stderr
            and after4 == before4
        )
        cases.append({
            "name": "conflicting --squash-msg and commit message",
            "kind": "failure",
            "args": args4,
            "before_state": before4,
            "after_state": after4,
            "expected": {"exit_code": 1, "stderr_contains": "When commit message is given, --squash-msg is not allowed.", "state_unchanged": True},
            "actual": {"exit_code": res4.returncode, "stdout": res4.stdout.strip(), "stderr": res4.stderr.strip()},
            "passed": ok4,
        })

        # 6. CLI Case: non-existent branch
        before5 = repo_state(repo3, env)
        args5 = ["git", "squash", "missing-branch"]
        res5 = run_cmd(args5, cwd=repo3, env=env)
        after5 = repo_state(repo3, env)
        ok5 = (
            res5.returncode == 1
            and "Source branch or commit reference required." in res5.stderr
            and after5 == before5
        )
        cases.append({
            "name": "non-existent branch",
            "kind": "failure",
            "args": args5,
            "before_state": before5,
            "after_state": after5,
            "expected": {"exit_code": 1, "stderr_contains": "Source branch or commit reference required.", "state_unchanged": True},
            "actual": {"exit_code": res5.returncode, "stdout": res5.stdout.strip(), "stderr": res5.stderr.strip()},
            "passed": ok5,
        })

        # 7. CLI Case: default-branch warning aborts when declined
        before6 = repo_state(repo3, env)
        args6 = ["git", "squash", "main"]
        res6 = run_cmd(args6, cwd=repo3, env=env, stdin_input="n\n")
        after6 = repo_state(repo3, env)
        ok6 = (
            res6.returncode == 1
            and "Exiting" in res6.stdout
            and after6 == before6
        )
        cases.append({
            "name": "declining default branch squash aborts",
            "kind": "failure",
            "args": args6,
            "before_state": before6,
            "after_state": after6,
            "expected": {"exit_code": 1, "stdout_contains": "Exiting", "state_unchanged": True},
            "actual": {"exit_code": res6.returncode, "stdout": res6.stdout.strip(), "stderr": res6.stderr.strip()},
            "passed": ok6,
        })

        success_count = sum(1 for c in cases if c["kind"] == "success" and c["passed"])
        failure_count = sum(1 for c in cases if c["kind"] == "failure" and c["passed"])
        all_passed = all(c["passed"] for c in cases) and success_count >= 1 and failure_count >= 1

        report = {
            "task": "R13-T001",
            "item": "git-squash",
            "tool_versions": versions,
            "summary": {
                "total_cases": len(cases),
                "passed_cases": sum(1 for c in cases if c["passed"]),
                "success_cases_passed": success_count,
                "failure_cases_passed": failure_count,
                "all_passed": all_passed,
            },
            "cases": cases,
        }

        WORK_DIR.mkdir(parents=True, exist_ok=True)
        RESULTS_PATH.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

        for c in cases:
            status_str = "PASS" if c["passed"] else "FAIL"
            print(f"[{status_str}] {c['name']} (args={c['args']}, exit={c['actual'].get('exit_code')})")

        if not all_passed:
            print("Verification failed.", file=sys.stderr)
            return 1

        print(f"All {len(cases)} checks passed. Results saved to {RESULTS_PATH.relative_to(REPO_ROOT)}")
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
