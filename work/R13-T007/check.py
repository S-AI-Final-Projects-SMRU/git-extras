#!/usr/bin/env python3
"""Verification harness for R13-T007 (git-sed).

Runs the repository's native check (`make test`), the focused Bats suite
(`tests/git-sed.bats`), and isolated CLI checks in a temporary Git repository
with commits A/B/C, branches main/topic, and a local bare remote, including
the complete usage example documented in man/git-sed.md.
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
    """Capture relevant repository state (branch, HEAD, commit count, app.txt, status)."""
    branch = run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_dir, env=env).stdout.strip()
    head = run_cmd(["git", "rev-parse", "--short", "HEAD"], cwd=repo_dir, env=env).stdout.strip()
    count_str = run_cmd(["git", "rev-list", "--count", "HEAD"], cwd=repo_dir, env=env).stdout.strip()
    subject = run_cmd(["git", "log", "-1", "--format=%s"], cwd=repo_dir, env=env).stdout.strip()
    status = run_cmd(["git", "status", "--short"], cwd=repo_dir, env=env).stdout.strip()
    app_txt = (repo_dir / "app.txt").read_text(encoding="utf-8").strip() if (repo_dir / "app.txt").exists() else None
    return {
        "branch": branch,
        "head": head,
        "commit_count": int(count_str),
        "head_subject": subject,
        "app_txt": app_txt,
        "status": status,
    }


def setup_temp_repo(base_dir: Path, env: dict[str, str]) -> Path:
    """Create a temporary Git repo with commits A/B/C, branches main/topic, and a local bare remote."""
    remote_dir = base_dir / "remote.git"
    repo_dir = base_dir / "repo"

    assert run_cmd(["git", "init", "--bare", "--initial-branch", "main", str(remote_dir)], cwd=base_dir, env=env).returncode == 0
    assert run_cmd(["git", "init", "--initial-branch", "main", str(repo_dir)], cwd=base_dir, env=env).returncode == 0
    assert run_cmd(["git", "config", "user.name", "Test User"], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "config", "user.email", "test@example.com"], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "remote", "add", "origin", str(remote_dir)], cwd=repo_dir, env=env).returncode == 0

    (repo_dir / "app.txt").write_text("foo foo\n", encoding="utf-8")
    assert run_cmd(["git", "add", "app.txt"], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "commit", "-m", "Commit A"], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "push", "-u", "origin", "main"], cwd=repo_dir, env=env).returncode == 0

    assert run_cmd(["git", "checkout", "-b", "topic"], cwd=repo_dir, env=env).returncode == 0
    (repo_dir / "b.txt").write_text("B\n", encoding="utf-8")
    assert run_cmd(["git", "add", "b.txt"], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "commit", "-m", "Commit B"], cwd=repo_dir, env=env).returncode == 0
    (repo_dir / "c.txt").write_text("C\n", encoding="utf-8")
    assert run_cmd(["git", "add", "c.txt"], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "commit", "-m", "Commit C"], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "push", "-u", "origin", "topic"], cwd=repo_dir, env=env).returncode == 0

    return repo_dir


def run_make_test(env: dict[str, str]) -> dict[str, object]:
    """Run the repository's native check (`make test`) and require exit code 0."""
    args = ["make", "test"]
    res = run_cmd(args, cwd=REPO_ROOT, env=env)
    ok_lines = [line for line in res.stdout.splitlines() if re.match(r"^ok \d+ ", line)]
    not_ok_lines = [line for line in res.stdout.splitlines() if re.match(r"^not ok \d+ ", line)]
    passed = res.returncode == 0 and len(ok_lines) > 0 and len(not_ok_lines) == 0

    return {
        "name": "make test",
        "kind": "native_make_test",
        "args": args,
        "expected": {"exit_code": 0, "min_cases": 1, "failed_cases": 0},
        "actual": {
            "exit_code": res.returncode,
            "passed_cases": len(ok_lines),
            "failed_cases": len(not_ok_lines),
            "not_ok_lines": not_ok_lines,
        },
        "passed": passed,
    }


def run_bats_suite(env: dict[str, str]) -> dict[str, object]:
    """Run tests/git-sed.bats and verify all test cases pass."""
    args = ["bats", str(REPO_ROOT / "tests" / "git-sed.bats")]
    res = run_cmd(args, cwd=REPO_ROOT, env=env)
    ok_lines = [line for line in res.stdout.splitlines() if re.match(r"^ok \d+ ", line)]
    not_ok_lines = [line for line in res.stdout.splitlines() if re.match(r"^not ok \d+ ", line)]

    passed = res.returncode == 0 and len(ok_lines) > 0 and len(not_ok_lines) == 0
    return {
        "name": "bats tests/git-sed.bats",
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
    with tempfile.TemporaryDirectory(prefix="r13-t007-") as tmp:
        tmp_path = Path(tmp)
        temp_bin = tmp_path / "bin"
        install_command_to_temp_bin("sed", temp_bin)

        env = os.environ.copy()
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        env["GIT_CONFIG_GLOBAL"] = str(tmp_path / "gitconfig")
        env["PATH"] = f"{temp_bin}:{REPO_ROOT / 'bin'}:{env.get('PATH', '')}"

        versions = get_tool_versions(env)
        cases: list[dict[str, object]] = []

        # 1. Native make test & Bats suite
        cases.append(run_make_test(env))
        cases.append(run_bats_suite(env))

        # 2. CLI Case: documented example in man/git-sed.md
        (tmp_path / "case1").mkdir()
        repo1 = setup_temp_repo(tmp_path / "case1", env)
        before1 = repo_state(repo1, env)
        args1 = ["git", "sed", "-c", "-f", "g", "foo", "bar"]
        res1 = run_cmd(args1, cwd=repo1, env=env)
        after1 = repo_state(repo1, env)
        ok1 = (
            res1.returncode == 0
            and "replace foo with bar" in res1.stdout
            and before1["commit_count"] == 3
            and after1["commit_count"] == 4
            and after1["head_subject"] == "replace foo with bar"
            and after1["app_txt"] == "bar bar"
            and after1["status"] == ""
        )
        cases.append({
            "name": "documented example: git sed -c -f g foo bar",
            "kind": "success",
            "args": args1,
            "before_state": before1,
            "after_state": after1,
            "expected": {"exit_code": 0, "commit_count": 4, "head_subject": "replace foo with bar", "app_txt": "bar bar", "status": ""},
            "actual": {"exit_code": res1.returncode, "stdout": res1.stdout.strip(), "stderr": res1.stderr.strip()},
            "passed": ok1,
        })

        # 3. CLI Case: --commit fails when working tree is dirty
        (tmp_path / "case2").mkdir()
        repo2 = setup_temp_repo(tmp_path / "case2", env)
        (repo2 / "app.txt").write_text("foo foo\ndirty\n", encoding="utf-8")
        before2 = repo_state(repo2, env)
        args2 = ["git", "sed", "--commit", "foo", "bar"]
        res2 = run_cmd(args2, cwd=repo2, env=env)
        after2 = repo_state(repo2, env)
        ok2 = (
            res2.returncode == 1
            and "you need to commit your changes before running with --commit" in res2.stdout
            and after2 == before2
        )
        cases.append({
            "name": "--commit fails cleanly on dirty working tree",
            "kind": "failure",
            "args": args2,
            "before_state": before2,
            "after_state": after2,
            "expected": {"exit_code": 1, "stdout_contains": "you need to commit your changes before running with --commit", "state_unchanged": True},
            "actual": {"exit_code": res2.returncode, "stdout": res2.stdout.strip(), "stderr": res2.stderr.strip()},
            "passed": ok2,
        })

        # 4. CLI Case: --flags missing argument
        before3 = repo_state(repo1, env)
        args3 = ["git", "sed", "--flags"]
        res3 = run_cmd(args3, cwd=repo1, env=env)
        after3 = repo_state(repo1, env)
        ok3 = (
            res3.returncode == 1
            and "missing argument for --flags" in res3.stdout
            and after3 == before3
        )
        cases.append({
            "name": "--flags without argument fails cleanly",
            "kind": "failure",
            "args": args3,
            "before_state": before3,
            "after_state": after3,
            "expected": {"exit_code": 1, "stdout_contains": "missing argument for --flags", "state_unchanged": True},
            "actual": {"exit_code": res3.returncode, "stdout": res3.stdout.strip(), "stderr": res3.stderr.strip()},
            "passed": ok3,
        })

        success_count = sum(1 for c in cases if c["kind"] == "success" and c["passed"])
        failure_count = sum(1 for c in cases if c["kind"] == "failure" and c["passed"])
        all_passed = all(c["passed"] for c in cases) and success_count >= 1 and failure_count >= 1

        report = {
            "task": "R13-T007",
            "item": "git-sed",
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
