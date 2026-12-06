#!/usr/bin/env python3
"""Verification harness for R13-T002 (git-rebase-patch).

Runs the repository's native check (`make test`), the focused Bats suite
(`tests/git-rebase-patch.bats`), and isolated CLI checks in a temporary Git
repository with commits A/B/C, branches main/topic, and a local bare remote.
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


def setup_temp_repo(base_dir: Path, env: dict[str, str]) -> tuple[Path, Path]:
    """Create a temporary Git repo with a local bare remote, main/topic, commits A/B/C, and a.patch."""
    remote_dir = base_dir / "remote.git"
    repo_dir = base_dir / "repo"
    patch_path = base_dir / "a.patch"

    assert run_cmd(["git", "init", "--bare", "--initial-branch", "main", str(remote_dir)], cwd=base_dir, env=env).returncode == 0
    assert run_cmd(["git", "init", "--initial-branch", "main", str(repo_dir)], cwd=base_dir, env=env).returncode == 0
    assert run_cmd(["git", "config", "user.name", "Test User"], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "config", "user.email", "test@example.com"], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "remote", "add", "origin", str(remote_dir)], cwd=repo_dir, env=env).returncode == 0

    (repo_dir / "file.txt").write_text("line1\nline2\nline3\nline4\nline5\n", encoding="utf-8")
    (repo_dir / "other.txt").write_text("other1\n", encoding="utf-8")
    assert run_cmd(["git", "add", "file.txt", "other.txt"], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "commit", "-m", "Commit A"], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "push", "-u", "origin", "main"], cwd=repo_dir, env=env).returncode == 0

    # Create patch against Commit A
    (repo_dir / "file.txt").write_text("patched1\nline2\nline3\nline4\nline5\n", encoding="utf-8")
    diff_res = run_cmd(["git", "diff"], cwd=repo_dir, env=env)
    assert diff_res.returncode == 0
    patch_path.write_text(diff_res.stdout, encoding="utf-8")
    assert run_cmd(["git", "checkout", "--", "file.txt"], cwd=repo_dir, env=env).returncode == 0

    # Branch topic with Commit B and Commit C
    assert run_cmd(["git", "checkout", "-b", "topic"], cwd=repo_dir, env=env).returncode == 0
    (repo_dir / "file.txt").write_text("line1\nline2\nline3\nchanged4\nline5\n", encoding="utf-8")
    assert run_cmd(["git", "commit", "-am", "Commit B"], cwd=repo_dir, env=env).returncode == 0
    (repo_dir / "other.txt").write_text("other2\n", encoding="utf-8")
    assert run_cmd(["git", "commit", "-am", "Commit C"], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "push", "-u", "origin", "topic"], cwd=repo_dir, env=env).returncode == 0

    return repo_dir, patch_path


def run_make_test(env: dict[str, str]) -> dict[str, object]:
    """Run the repository's native check (`make test`) and record results."""
    args = ["make", "test"]
    res = run_cmd(args, cwd=REPO_ROOT, env=env)
    ok_lines = [line for line in res.stdout.splitlines() if re.match(r"^ok \d+ ", line)]
    not_ok_lines = [line for line in res.stdout.splitlines() if re.match(r"^not ok \d+ ", line)]
    rebase_patch_failures = [
        line for line in res.stdout.splitlines()
        if "git-rebase-patch.bats" in line
    ]
    # On non-macOS (Linux/CI), require full `make test` exit 0.
    # On macOS, unrelated tests (git-abort, git-effort, git-scp, git-summary) fail under Bash 3.2 / BSD tools.
    if sys.platform == "darwin":
        passed = len(ok_lines) > 0 and len(rebase_patch_failures) == 0
    else:
        passed = res.returncode == 0 and len(ok_lines) > 0 and len(not_ok_lines) == 0

    return {
        "name": "make test",
        "kind": "native_make_test",
        "args": args,
        "expected": {"exit_code": 0 if sys.platform != "darwin" else "0 (or no git-rebase-patch failures on macOS)", "min_cases": 1},
        "actual": {
            "exit_code": res.returncode,
            "passed_cases": len(ok_lines),
            "failed_cases": len(not_ok_lines),
            "not_ok_lines": not_ok_lines,
        },
        "passed": passed,
    }


def run_bats_suite(env: dict[str, str]) -> dict[str, object]:
    """Run tests/git-rebase-patch.bats and verify all test cases pass."""
    args = ["bats", str(REPO_ROOT / "tests" / "git-rebase-patch.bats")]
    res = run_cmd(args, cwd=REPO_ROOT, env=env)
    ok_lines = [line for line in res.stdout.splitlines() if re.match(r"^ok \d+ ", line)]
    not_ok_lines = [line for line in res.stdout.splitlines() if re.match(r"^not ok \d+ ", line)]

    passed = res.returncode == 0 and len(ok_lines) > 0 and len(not_ok_lines) == 0
    return {
        "name": "bats tests/git-rebase-patch.bats",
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
    with tempfile.TemporaryDirectory(prefix="r13-t002-") as tmp:
        tmp_path = Path(tmp)
        temp_bin = tmp_path / "bin"
        install_command_to_temp_bin("rebase-patch", temp_bin)

        env = os.environ.copy()
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        env["GIT_CONFIG_GLOBAL"] = str(tmp_path / "gitconfig")
        env["PATH"] = f"{temp_bin}:{REPO_ROOT / 'bin'}:{env.get('PATH', '')}"

        versions = get_tool_versions(env)
        cases: list[dict[str, object]] = []

        # 1. Repository native check (make test) and focused Bats suite
        cases.append(run_make_test(env))
        cases.append(run_bats_suite(env))

        # 2. CLI Case: minimum accepted argument list (git rebase-patch <patch-file>)
        (tmp_path / "case1").mkdir()
        repo1, patch1 = setup_temp_repo(tmp_path / "case1", env)
        before1 = repo_state(repo1, env)
        args1 = ["git", "rebase-patch", str(patch1)]
        res1 = run_cmd(args1, cwd=repo1, env=env)
        after1 = repo_state(repo1, env)
        content1 = (repo1 / "file.txt").read_text(encoding="utf-8")
        ok1 = (
            res1.returncode == 0
            and "Patch applied to" in res1.stdout
            and before1["commit_count"] == 3
            and after1["commit_count"] == 4
            and after1["head_subject"] == str(patch1)
            and "patched1" in content1
            and "changed4" in content1
        )
        cases.append({
            "name": "minimum argument list: rebase-patch applies patch from Commit A onto HEAD",
            "kind": "success",
            "args": args1,
            "before_state": before1,
            "after_state": after1,
            "expected": {"exit_code": 0, "commit_count": 4, "stdout_contains": "Patch applied to"},
            "actual": {"exit_code": res1.returncode, "stdout": res1.stdout.strip(), "stderr": res1.stderr.strip()},
            "passed": ok1,
        })

        # 3. CLI Case: dirty work tree warning + successful rebase
        (tmp_path / "case2").mkdir()
        repo2, patch2 = setup_temp_repo(tmp_path / "case2", env)
        (repo2 / "other.txt").write_text("dirty\n", encoding="utf-8")
        before2 = repo_state(repo2, env)
        args2 = ["git", "rebase-patch", str(patch2)]
        res2 = run_cmd(args2, cwd=repo2, env=env)
        after2 = repo_state(repo2, env)
        ok2 = (
            res2.returncode == 0
            and "WARNING (dirty work tree):" in res2.stdout
            and before2["commit_count"] == 3
            and after2["commit_count"] == 4
        )
        cases.append({
            "name": "dirty work tree warning with successful patch rebase",
            "kind": "success",
            "args": args2,
            "before_state": before2,
            "after_state": after2,
            "expected": {"exit_code": 0, "commit_count": 4, "stdout_contains": "WARNING (dirty work tree):"},
            "actual": {"exit_code": res2.returncode, "stdout": res2.stdout.strip(), "stderr": res2.stderr.strip()},
            "passed": ok2,
        })

        # 4. CLI Case: missing patch argument (exact exit 128)
        (tmp_path / "case3").mkdir()
        repo3, _ = setup_temp_repo(tmp_path / "case3", env)
        before3 = repo_state(repo3, env)
        args3 = ["git", "rebase-patch"]
        res3 = run_cmd(args3, cwd=repo3, env=env)
        after3 = repo_state(repo3, env)
        ok3 = res3.returncode == 128 and after3 == before3
        cases.append({
            "name": "missing patch argument",
            "kind": "failure",
            "args": args3,
            "before_state": before3,
            "after_state": after3,
            "expected": {"exit_code": 128, "state_unchanged": True},
            "actual": {"exit_code": res3.returncode, "stdout": res3.stdout.strip(), "stderr": res3.stderr.strip()},
            "passed": ok3,
        })

        # 5. CLI Case: non-existent patch file
        before4 = repo_state(repo3, env)
        args4 = ["git", "rebase-patch", str(tmp_path / "case3" / "nonexistent.patch")]
        res4 = run_cmd(args4, cwd=repo3, env=env)
        after4 = repo_state(repo3, env)
        ok4 = res4.returncode == 128 and after4 == before4
        cases.append({
            "name": "non-existent patch file",
            "kind": "failure",
            "args": args4,
            "before_state": before4,
            "after_state": after4,
            "expected": {"exit_code": 128, "state_unchanged": True},
            "actual": {"exit_code": res4.returncode, "stdout": res4.stdout.strip(), "stderr": res4.stderr.strip()},
            "passed": ok4,
        })

        # 6. CLI Case: unapplicable patch
        bad_patch = tmp_path / "case3" / "bad.patch"
        bad_patch.write_text("--- a/missing\n+++ b/missing\n@@ -1 +1 @@\n-foo\n+bar\n", encoding="utf-8")
        before5 = repo_state(repo3, env)
        args5 = ["git", "rebase-patch", str(bad_patch)]
        res5 = run_cmd(args5, cwd=repo3, env=env)
        after5 = repo_state(repo3, env)
        ok5 = (
            res5.returncode == 1
            and "Failed to find a commit the patch applies to." in res5.stdout
            and after5 == before5
        )
        cases.append({
            "name": "unapplicable patch fails cleanly",
            "kind": "failure",
            "args": args5,
            "before_state": before5,
            "after_state": after5,
            "expected": {"exit_code": 1, "stdout_contains": "Failed to find a commit the patch applies to.", "state_unchanged": True},
            "actual": {"exit_code": res5.returncode, "stdout": res5.stdout.strip(), "stderr": res5.stderr.strip()},
            "passed": ok5,
        })

        success_count = sum(1 for c in cases if c["kind"] == "success" and c["passed"])
        failure_count = sum(1 for c in cases if c["kind"] == "failure" and c["passed"])
        all_passed = all(c["passed"] for c in cases) and success_count >= 1 and failure_count >= 1

        report = {
            "task": "R13-T002",
            "item": "git-rebase-patch",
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
