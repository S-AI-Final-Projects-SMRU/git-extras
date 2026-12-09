#!/usr/bin/env python3
"""Verification harness for R13-T005 (git-undo).

Runs the repository's native check (`make test`), the focused Bats suite
(`tests/git-undo.bats`), and isolated CLI checks in a temporary Git repository
with commits A/B/C, branches main/topic, a local bare remote, stubbed external
commands, and a missing-dependency check.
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


def install_command_to_temp_bin(command_name: str, bin_dir: Path) -> None:
    """Assemble git-<command_name> into an isolated temp bin dir like test_util.install_command."""
    bin_dir.mkdir(parents=True, exist_ok=True)
    src_lines = (REPO_ROOT / "bin" / f"git-{command_name}").read_text(encoding="utf-8").splitlines(keepends=True)
    parts = [
        src_lines[0],
        (REPO_ROOT / "helper" / "reset-env").read_text(encoding="utf-8"),
        (REPO_ROOT / "helper" / "git-extra-utility").read_text(encoding="utf-8"),
        (REPO_ROOT / "helper" / "is-git-repo").read_text(encoding="utf-8"),
        (REPO_ROOT / "helper" / "has-git-commit").read_text(encoding="utf-8"),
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
    """Capture relevant repository state (branch, HEAD, commit count, staged/unstaged status)."""
    branch = run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_dir, env=env).stdout.strip()
    head = run_cmd(["git", "rev-parse", "--short", "HEAD"], cwd=repo_dir, env=env).stdout.strip()
    count_str = run_cmd(["git", "rev-list", "--count", "HEAD"], cwd=repo_dir, env=env).stdout.strip()
    subject = run_cmd(["git", "log", "-1", "--format=%s"], cwd=repo_dir, env=env).stdout.strip()
    staged = run_cmd(["git", "diff", "--cached", "--name-only"], cwd=repo_dir, env=env).stdout.splitlines()
    unstaged = run_cmd(["git", "diff", "--name-only"], cwd=repo_dir, env=env).stdout.splitlines()
    return {
        "branch": branch,
        "head": head,
        "commit_count": int(count_str),
        "head_subject": subject,
        "staged_files": staged,
        "unstaged_files": unstaged,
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
    """Run tests/git-undo.bats and verify all test cases pass."""
    args = ["bats", str(REPO_ROOT / "tests" / "git-undo.bats")]
    res = run_cmd(args, cwd=REPO_ROOT, env=env)
    ok_lines = [line for line in res.stdout.splitlines() if re.match(r"^ok \d+ ", line)]
    not_ok_lines = [line for line in res.stdout.splitlines() if re.match(r"^not ok \d+ ", line)]

    passed = res.returncode == 0 and len(ok_lines) > 0 and len(not_ok_lines) == 0
    return {
        "name": "bats tests/git-undo.bats",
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
    with tempfile.TemporaryDirectory(prefix="r13-t005-") as tmp:
        tmp_path = Path(tmp)
        temp_bin = tmp_path / "bin"
        install_command_to_temp_bin("undo", temp_bin)

        env = os.environ.copy()
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        env["GIT_CONFIG_GLOBAL"] = str(tmp_path / "gitconfig")
        env["PATH"] = f"{temp_bin}:{REPO_ROOT / 'bin'}:{env.get('PATH', '')}"

        versions = get_tool_versions(env)
        cases: list[dict[str, object]] = []

        # 1. Native make test & Bats suite
        cases.append(run_make_test(env))
        cases.append(run_bats_suite(env))

        # 2. CLI Case: git undo --soft 2
        (tmp_path / "case1").mkdir()
        repo1 = setup_temp_repo(tmp_path / "case1", env)
        before1 = repo_state(repo1, env)
        args1 = ["git", "undo", "--soft", "2"]
        res1 = run_cmd(args1, cwd=repo1, env=env)
        after1 = repo_state(repo1, env)
        ok1 = (
            res1.returncode == 0
            and before1["commit_count"] == 3
            and after1["commit_count"] == 1
            and after1["head_subject"] == "Commit A"
            and after1["staged_files"] == []
            and after1["unstaged_files"] == ["file.txt"]
        )
        cases.append({
            "name": "git undo --soft 2 rolls back 2 commits and unstages changes",
            "kind": "success",
            "args": args1,
            "before_state": before1,
            "after_state": after1,
            "expected": {"exit_code": 0, "commit_count": 1, "head_subject": "Commit A", "unstaged_files": ["file.txt"]},
            "actual": {"exit_code": res1.returncode, "stdout": res1.stdout.strip(), "stderr": res1.stderr.strip()},
            "passed": ok1,
        })

        # 3. CLI Case: git undo --hard with stubbed git binary
        stub_bin = tmp_path / "stub_bin"
        stub_bin.mkdir()
        stub_log = tmp_path / "stub_git.log"
        stub_script = stub_bin / "git"
        stub_script.write_text(
            "#!/usr/bin/env bash\n"
            f'printf "%s\\n" "$*" >> "{stub_log}"\n'
            'if [ "$1" = "rev-parse" ] && [ "$2" = "--git-dir" ]; then echo ".git"; exit 0; fi\n'
            'if [ "$1" = "rev-parse" ] && [ "$2" = "--short" ]; then echo "abc1234"; exit 0; fi\n'
            'if [ "$1" = "rev-list" ] && [ "$2" = "--count" ]; then echo "3"; exit 0; fi\n'
            "exit 0\n",
            encoding="utf-8",
        )
        stub_script.chmod(0o755)
        stub_env = env.copy()
        stub_env["PATH"] = f"{stub_bin}:{env['PATH']}"
        args2 = [str(temp_bin / "git-undo"), "--hard"]
        res2 = run_cmd(args2, cwd=repo1, env=stub_env)
        logged = stub_log.read_text(encoding="utf-8").splitlines() if stub_log.exists() else []
        ok2 = res2.returncode == 0 and "reset --hard HEAD~1" in logged
        cases.append({
            "name": "stubbed git captures exact reset --hard HEAD~1 invocation",
            "kind": "success",
            "args": args2,
            "before_state": {"stub_log": []},
            "after_state": {"stub_log": logged},
            "expected": {"exit_code": 0, "logged_contains": "reset --hard HEAD~1"},
            "actual": {"exit_code": res2.returncode, "stdout": res2.stdout.strip(), "stderr": res2.stderr.strip()},
            "passed": ok2,
        })

        # 4. CLI Case: missing git dependency in PATH
        empty_bin = tmp_path / "empty_bin"
        empty_bin.mkdir()
        missing_env = {"PATH": str(empty_bin)}
        args3 = ["/bin/bash", str(REPO_ROOT / "bin" / "git-undo")]
        res3 = run_cmd(args3, cwd=repo1, env=missing_env)
        ok3 = res3.returncode == 127 and "git: command not found" in res3.stderr
        cases.append({
            "name": "missing git dependency fails with exit 127",
            "kind": "failure",
            "args": args3,
            "before_state": {"PATH": str(empty_bin)},
            "after_state": {"PATH": str(empty_bin)},
            "expected": {"exit_code": 127, "stderr_contains": "git: command not found"},
            "actual": {"exit_code": res3.returncode, "stdout": res3.stdout.strip(), "stderr": res3.stderr.strip()},
            "passed": ok3,
        })

        # 5. CLI Case: invalid parameter (--unknown)
        (tmp_path / "case4").mkdir()
        repo4 = setup_temp_repo(tmp_path / "case4", env)
        before4 = repo_state(repo4, env)
        args4 = ["git", "undo", "--unknown"]
        res4 = run_cmd(args4, cwd=repo4, env=env)
        after4 = repo_state(repo4, env)
        ok4 = res4.returncode == 1 and "Invalid parameter: --unknown" in res4.stdout and after4 == before4
        cases.append({
            "name": "invalid parameter fails cleanly without changing HEAD",
            "kind": "failure",
            "args": args4,
            "before_state": before4,
            "after_state": after4,
            "expected": {"exit_code": 1, "stdout_contains": "Invalid parameter: --unknown", "state_unchanged": True},
            "actual": {"exit_code": res4.returncode, "stdout": res4.stdout.strip(), "stderr": res4.stderr.strip()},
            "passed": ok4,
        })

        success_count = sum(1 for c in cases if c["kind"] == "success" and c["passed"])
        failure_count = sum(1 for c in cases if c["kind"] == "failure" and c["passed"])
        all_passed = all(c["passed"] for c in cases) and success_count >= 1 and failure_count >= 1

        report = {
            "task": "R13-T005",
            "item": "git-undo",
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
