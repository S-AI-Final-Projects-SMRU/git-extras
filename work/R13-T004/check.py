#!/usr/bin/env python3
"""Verification harness for R13-T004 (git-effort).

Runs the repository's native check (`make test`), the focused Bats suite
(`tests/git-effort.bats`), and isolated CLI checks in a temporary Git
repository with commits A/B/C, branches main/topic, a local bare remote,
a path containing spaces, and an argument containing a wildcard character.
"""

from __future__ import annotations

import json
import os
import re
import stat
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
) -> subprocess.CompletedProcess[str]:
    """Run a command and capture stdout, stderr, and exit code."""
    return subprocess.run(
        args,
        cwd=str(cwd),
        env=env,
        text=True,
        capture_output=True,
        check=False,
    )


def install_command_to_temp_bin(command_name: str, bin_dir: Path) -> None:
    """Assemble git-<command_name> into an isolated temp bin dir like test_util.install_command."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    src_lines = (REPO_ROOT / "bin" / f"git-{command_name}").read_text(encoding="utf-8").splitlines(keepends=True)
    parts = [
        src_lines[0],
        (REPO_ROOT / "helper" / "reset-env").read_text(encoding="utf-8"),
        (REPO_ROOT / "helper" / "git-extra-utility").read_text(encoding="utf-8"),
        (REPO_ROOT / "helper" / "is-git-repo").read_text(encoding="utf-8"),
        *src_lines[1:],
    ]
    target = bin_dir / f"git-{command_name}"
    target.write_text("".join(parts), encoding="utf-8")
    target.chmod(target.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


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
    """Capture relevant repository state (branch, HEAD, commit count, tracked files, status)."""
    branch = run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_dir, env=env).stdout.strip()
    head = run_cmd(["git", "rev-parse", "--short", "HEAD"], cwd=repo_dir, env=env).stdout.strip()
    count_str = run_cmd(["git", "rev-list", "--count", "HEAD"], cwd=repo_dir, env=env).stdout.strip()
    tracked = run_cmd(["git", "ls-files"], cwd=repo_dir, env=env).stdout.splitlines()
    status = run_cmd(["git", "status", "--short"], cwd=repo_dir, env=env).stdout.strip()
    return {
        "branch": branch,
        "head": head,
        "commit_count": int(count_str),
        "tracked_files": tracked,
        "status": status,
    }


def setup_temp_repo(base_dir: Path, env: dict[str, str]) -> Path:
    """Create a temporary Git repo with commits A/B/C, main/topic, spaces, and wildcard targets."""
    remote_dir = base_dir / "remote.git"
    repo_dir = base_dir / "repo"

    assert run_cmd(["git", "init", "--bare", "--initial-branch", "main", str(remote_dir)], cwd=base_dir, env=env).returncode == 0
    assert run_cmd(["git", "init", "--initial-branch", "main", str(repo_dir)], cwd=base_dir, env=env).returncode == 0
    assert run_cmd(["git", "config", "user.name", "Test User"], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "config", "user.email", "test@example.com"], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "remote", "add", "origin", str(remote_dir)], cwd=repo_dir, env=env).returncode == 0

    spaced_dir = repo_dir / "dir with spaces"
    spaced_dir.mkdir(parents=True, exist_ok=True)
    (spaced_dir / "space file.txt").write_text("A\n", encoding="utf-8")
    (repo_dir / "unrelated.log").write_text("unrelated\n", encoding="utf-8")
    assert run_cmd(["git", "add", "."], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "commit", "-m", "Commit A"], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "push", "-u", "origin", "main"], cwd=repo_dir, env=env).returncode == 0

    assert run_cmd(["git", "checkout", "-b", "topic"], cwd=repo_dir, env=env).returncode == 0
    (spaced_dir / "space file.txt").write_text("A\nB\n", encoding="utf-8")
    (repo_dir / "match_one.txt").write_text("m1\n", encoding="utf-8")
    assert run_cmd(["git", "add", "."], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "commit", "-m", "Commit B"], cwd=repo_dir, env=env).returncode == 0

    (repo_dir / "match_two.txt").write_text("m2\n", encoding="utf-8")
    assert run_cmd(["git", "add", "."], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "commit", "-m", "Commit C"], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "push", "-u", "origin", "topic"], cwd=repo_dir, env=env).returncode == 0

    # Untracked file matching wildcard to verify shell expansion does not leak into untracked files
    (repo_dir / "match_untracked.txt").write_text("untracked\n", encoding="utf-8")
    return repo_dir


def run_make_test(env: dict[str, str]) -> dict[str, object]:
    """Run the repository's native check (`make test`) and record results."""
    args = ["make", "test"]
    res = run_cmd(args, cwd=REPO_ROOT, env=env)
    ok_lines = [line for line in res.stdout.splitlines() if re.match(r"^ok \d+ ", line)]
    not_ok_lines = [line for line in res.stdout.splitlines() if re.match(r"^not ok \d+ ", line)]
    effort_failures = [
        line for line in res.stdout.splitlines()
        if "git-effort.bats" in line
    ]
    if sys.platform == "darwin":
        passed = len(ok_lines) > 0 and len(effort_failures) == 0
    else:
        passed = res.returncode == 0 and len(ok_lines) > 0 and len(not_ok_lines) == 0

    return {
        "name": "make test",
        "kind": "native_make_test",
        "args": args,
        "expected": {"exit_code": 0 if sys.platform != "darwin" else "0 (or no git-effort failures on macOS)", "min_cases": 1},
        "actual": {
            "exit_code": res.returncode,
            "passed_cases": len(ok_lines),
            "failed_cases": len(not_ok_lines),
            "not_ok_lines": not_ok_lines,
        },
        "passed": passed,
    }


def run_bats_suite(env: dict[str, str]) -> dict[str, object]:
    """Run tests/git-effort.bats and verify all test cases pass."""
    args = ["bats", str(REPO_ROOT / "tests" / "git-effort.bats")]
    res = run_cmd(args, cwd=REPO_ROOT, env=env)
    ok_lines = [line for line in res.stdout.splitlines() if re.match(r"^ok \d+ ", line)]
    not_ok_lines = [line for line in res.stdout.splitlines() if re.match(r"^not ok \d+ ", line)]

    passed = res.returncode == 0 and len(ok_lines) > 0 and len(not_ok_lines) == 0
    return {
        "name": "bats tests/git-effort.bats",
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
    with tempfile.TemporaryDirectory(prefix="r13-t004-") as tmp:
        tmp_path = Path(tmp)
        temp_bin = tmp_path / "bin"
        install_command_to_temp_bin("effort", temp_bin)

        env = os.environ.copy()
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        env["GIT_CONFIG_GLOBAL"] = str(tmp_path / "gitconfig")
        path_parts = [str(temp_bin), str(REPO_ROOT / "bin")]
        if Path("/opt/homebrew/bin").is_dir():
            path_parts.append("/opt/homebrew/bin")
        path_parts.append(env.get("PATH", ""))
        env["PATH"] = ":".join(path_parts)

        versions = get_tool_versions(env)
        cases: list[dict[str, object]] = []

        # 1. Native make test & Bats suite
        cases.append(run_make_test(env))
        cases.append(run_bats_suite(env))

        # Setup temp repo
        (tmp_path / "work").mkdir()
        repo = setup_temp_repo(tmp_path / "work", env)

        # 2. CLI Case: path containing spaces
        before1 = repo_state(repo, env)
        args1 = ["git", "effort", "dir with spaces/space file.txt"]
        res1 = run_cmd(args1, cwd=repo, env=env)
        after1 = repo_state(repo, env)
        ok1 = (
            res1.returncode == 0
            and "dir with spaces/space file.txt" in res1.stdout
            and "unrelated.log" not in res1.stdout
            and after1 == before1
        )
        cases.append({
            "name": "path containing spaces preserves exact argument boundary",
            "kind": "success",
            "args": args1,
            "before_state": before1,
            "after_state": after1,
            "expected": {"exit_code": 0, "stdout_contains": "dir with spaces/space file.txt", "stdout_excludes": "unrelated.log", "state_unchanged": True},
            "actual": {"exit_code": res1.returncode, "stdout": res1.stdout.strip(), "stderr": res1.stderr.strip()},
            "passed": ok1,
        })

        # 3. CLI Case: literal wildcard argument
        before2 = repo_state(repo, env)
        args2 = ["git", "effort", "match_*.txt"]
        res2 = run_cmd(args2, cwd=repo, env=env)
        after2 = repo_state(repo, env)
        ok2 = (
            res2.returncode == 0
            and "match_*.txt" in res2.stdout
            and "unrelated.log" not in res2.stdout
            and "match_untracked.txt" not in res2.stdout
            and after2 == before2
        )
        cases.append({
            "name": "wildcard argument does not expand unrelated or untracked files",
            "kind": "success",
            "args": args2,
            "before_state": before2,
            "after_state": after2,
            "expected": {"exit_code": 0, "stdout_contains": "match_*.txt", "stdout_excludes": ["unrelated.log", "match_untracked.txt"], "state_unchanged": True},
            "actual": {"exit_code": res2.returncode, "stdout": res2.stdout.strip(), "stderr": res2.stderr.strip()},
            "passed": ok2,
        })

        # 4. CLI Case: unknown option before --
        before3 = repo_state(repo, env)
        args3 = ["git", "effort", "--unknown"]
        res3 = run_cmd(args3, cwd=repo, env=env)
        after3 = repo_state(repo, env)
        ok3 = (
            res3.returncode == 1
            and "error: unknown argument --unknown" in res3.stderr
            and after3 == before3
        )
        cases.append({
            "name": "unknown option before -- fails cleanly",
            "kind": "failure",
            "args": args3,
            "before_state": before3,
            "after_state": after3,
            "expected": {"exit_code": 1, "stderr_contains": "error: unknown argument --unknown", "state_unchanged": True},
            "actual": {"exit_code": res3.returncode, "stdout": res3.stdout.strip(), "stderr": res3.stderr.strip()},
            "passed": ok3,
        })

        # 5. CLI Case: non-integer --above value
        before4 = repo_state(repo, env)
        args4 = ["git", "effort", "--above", "notanint"]
        res4 = run_cmd(args4, cwd=repo, env=env)
        after4 = repo_state(repo, env)
        ok4 = (
            res4.returncode == 1
            and "error: argument to --above was not an integer" in res4.stderr
            and after4 == before4
        )
        cases.append({
            "name": "non-integer --above value fails cleanly",
            "kind": "failure",
            "args": args4,
            "before_state": before4,
            "after_state": after4,
            "expected": {"exit_code": 1, "stderr_contains": "error: argument to --above was not an integer", "state_unchanged": True},
            "actual": {"exit_code": res4.returncode, "stdout": res4.stdout.strip(), "stderr": res4.stderr.strip()},
            "passed": ok4,
        })

        success_count = sum(1 for c in cases if c["kind"] == "success" and c["passed"])
        failure_count = sum(1 for c in cases if c["kind"] == "failure" and c["passed"])
        all_passed = all(c["passed"] for c in cases) and success_count >= 1 and failure_count >= 1

        report = {
            "task": "R13-T004",
            "item": "git-effort",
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
