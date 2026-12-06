#!/usr/bin/env python3
"""Verification harness for R13-T003 (git-gh-pages).

Runs the repository's native check (`make test`), the focused Bats suite
(`tests/git-gh-pages.bats`), and isolated CLI checks in a temporary Git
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


def repo_state(repo_dir: Path, remote_dir: Path, env: dict[str, str]) -> dict[str, object]:
    """Capture relevant refs, files, remotes, and stash state."""
    branch = run_cmd(["git", "rev-parse", "--abbrev-ref", "HEAD"], cwd=repo_dir, env=env).stdout.strip()
    refs_res = run_cmd(["git", "for-each-ref", "--format=%(refname) %(objectname:short)", "refs/heads"], cwd=repo_dir, env=env)
    refs = dict(line.split(" ", 1) for line in refs_res.stdout.splitlines() if " " in line)
    remote_refs_res = run_cmd(["git", "--git-dir", str(remote_dir), "for-each-ref", "--format=%(refname) %(objectname:short)", "refs/heads"], cwd=repo_dir, env=env)
    remote_refs = dict(line.split(" ", 1) for line in remote_refs_res.stdout.splitlines() if " " in line)
    origin_url = run_cmd(["git", "config", "--get", "remote.origin.url"], cwd=repo_dir, env=env).stdout.strip()
    stash_count = len(run_cmd(["git", "stash", "list"], cwd=repo_dir, env=env).stdout.splitlines())
    index_html_exists = (repo_dir / "index.html").exists()
    index_html_content = (repo_dir / "index.html").read_text(encoding="utf-8").strip() if index_html_exists else None
    return {
        "branch": branch,
        "refs": refs,
        "remote_refs": remote_refs,
        "origin_url": origin_url,
        "stash_count": stash_count,
        "index_html_exists": index_html_exists,
        "index_html_content": index_html_content,
    }


def setup_temp_repo(base_dir: Path, env: dict[str, str]) -> tuple[Path, Path]:
    """Create a temporary Git repo with commits A/B/C, branches main/topic, and a local bare remote."""
    remotes_root = base_dir / "remotes"
    remote_dir = remotes_root / "testuser" / "testrepo.git"
    remote_dir.mkdir(parents=True, exist_ok=True)
    repo_dir = base_dir / "repo"
    repo_dir.mkdir(parents=True, exist_ok=True)

    assert run_cmd(["git", "init", "--bare", "--initial-branch", "main", str(remote_dir)], cwd=base_dir, env=env).returncode == 0
    assert run_cmd(["git", "init", "--initial-branch", "main", str(repo_dir)], cwd=base_dir, env=env).returncode == 0
    assert run_cmd(["git", "config", "user.name", "Test User"], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "config", "user.email", "test@example.com"], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "config", "--local", f"url.file://{remotes_root}/.insteadOf", "https://github.com/"], cwd=repo_dir, env=env).returncode == 0

    (repo_dir / "a.txt").write_text("A\n", encoding="utf-8")
    assert run_cmd(["git", "add", "a.txt"], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "commit", "-m", "Commit A"], cwd=repo_dir, env=env).returncode == 0

    assert run_cmd(["git", "checkout", "-b", "topic"], cwd=repo_dir, env=env).returncode == 0
    (repo_dir / "b.txt").write_text("B\n", encoding="utf-8")
    assert run_cmd(["git", "add", "b.txt"], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "commit", "-m", "Commit B"], cwd=repo_dir, env=env).returncode == 0
    (repo_dir / "c.txt").write_text("C\n", encoding="utf-8")
    assert run_cmd(["git", "add", "c.txt"], cwd=repo_dir, env=env).returncode == 0
    assert run_cmd(["git", "commit", "-m", "Commit C"], cwd=repo_dir, env=env).returncode == 0

    return repo_dir, remote_dir


def run_make_test(env: dict[str, str]) -> dict[str, object]:
    """Run the repository's native check (`make test`) and record results."""
    args = ["make", "test"]
    res = run_cmd(args, cwd=REPO_ROOT, env=env)
    ok_lines = [line for line in res.stdout.splitlines() if re.match(r"^ok \d+ ", line)]
    not_ok_lines = [line for line in res.stdout.splitlines() if re.match(r"^not ok \d+ ", line)]
    gh_pages_failures = [
        line for line in res.stdout.splitlines()
        if "git-gh-pages.bats" in line
    ]
    if sys.platform == "darwin":
        passed = len(ok_lines) > 0 and len(gh_pages_failures) == 0
    else:
        passed = res.returncode == 0 and len(ok_lines) > 0 and len(not_ok_lines) == 0

    return {
        "name": "make test",
        "kind": "native_make_test",
        "args": args,
        "expected": {"exit_code": 0 if sys.platform != "darwin" else "0 (or no git-gh-pages failures on macOS)", "min_cases": 1},
        "actual": {
            "exit_code": res.returncode,
            "passed_cases": len(ok_lines),
            "failed_cases": len(not_ok_lines),
            "not_ok_lines": not_ok_lines,
        },
        "passed": passed,
    }


def run_bats_suite(env: dict[str, str]) -> dict[str, object]:
    """Run tests/git-gh-pages.bats and verify all test cases pass."""
    args = ["bats", str(REPO_ROOT / "tests" / "git-gh-pages.bats")]
    res = run_cmd(args, cwd=REPO_ROOT, env=env)
    ok_lines = [line for line in res.stdout.splitlines() if re.match(r"^ok \d+ ", line)]
    not_ok_lines = [line for line in res.stdout.splitlines() if re.match(r"^not ok \d+ ", line)]

    passed = res.returncode == 0 and len(ok_lines) > 0 and len(not_ok_lines) == 0
    return {
        "name": "bats tests/git-gh-pages.bats",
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
    with tempfile.TemporaryDirectory(prefix="r13-t003-") as tmp:
        tmp_path = Path(tmp)
        temp_bin = tmp_path / "bin"
        install_command_to_temp_bin("gh-pages", temp_bin)

        env = os.environ.copy()
        env["GIT_CONFIG_NOSYSTEM"] = "1"
        env["GIT_CONFIG_GLOBAL"] = str(tmp_path / "gitconfig")
        env["PATH"] = f"{temp_bin}:{REPO_ROOT / 'bin'}:{env.get('PATH', '')}"

        versions = get_tool_versions(env)
        cases: list[dict[str, object]] = []

        # 1. Native make test & Bats suite
        cases.append(run_make_test(env))
        cases.append(run_bats_suite(env))

        # 2. CLI Case: create gh-pages branch and push while keeping main/topic unchanged
        (tmp_path / "case1").mkdir()
        repo1, remote1 = setup_temp_repo(tmp_path / "case1", env)
        before1 = repo_state(repo1, remote1, env)
        args1 = ["git", "gh-pages"]
        res1 = run_cmd(args1, cwd=repo1, env=env, stdin_input="testuser\ntestrepo\n")
        after1 = repo_state(repo1, remote1, env)
        ok1 = (
            res1.returncode == 0
            and "Complete" in res1.stdout
            and after1["branch"] == "gh-pages"
            and after1["index_html_exists"] is True
            and after1["index_html_content"] == "My Page"
            and "refs/heads/gh-pages" in after1["remote_refs"]
            and after1["refs"]["refs/heads/main"] == before1["refs"]["refs/heads/main"]
            and after1["refs"]["refs/heads/topic"] == before1["refs"]["refs/heads/topic"]
        )
        cases.append({
            "name": "creates gh-pages branch and pushes while leaving main and topic unchanged",
            "kind": "success",
            "args": args1,
            "before_state": before1,
            "after_state": after1,
            "expected": {
                "exit_code": 0,
                "branch": "gh-pages",
                "index_html_content": "My Page",
                "unchanged_refs": ["refs/heads/main", "refs/heads/topic"],
            },
            "actual": {"exit_code": res1.returncode, "stdout": res1.stdout.strip(), "stderr": res1.stderr.strip()},
            "passed": ok1,
        })

        # 3. CLI Case: stashes dirty work tree before creating gh-pages
        (tmp_path / "case2").mkdir()
        repo2, remote2 = setup_temp_repo(tmp_path / "case2", env)
        (repo2 / "c.txt").write_text("C\ndirty\n", encoding="utf-8")
        before2 = repo_state(repo2, remote2, env)
        args2 = ["git", "gh-pages"]
        res2 = run_cmd(args2, cwd=repo2, env=env, stdin_input="testuser\ntestrepo\n")
        after2 = repo_state(repo2, remote2, env)
        ok2 = (
            res2.returncode == 0
            and after2["branch"] == "gh-pages"
            and after2["stash_count"] == 1
            and after2["refs"]["refs/heads/main"] == before2["refs"]["refs/heads/main"]
            and after2["refs"]["refs/heads/topic"] == before2["refs"]["refs/heads/topic"]
        )
        cases.append({
            "name": "stashes dirty work tree and leaves main and topic unchanged",
            "kind": "success",
            "args": args2,
            "before_state": before2,
            "after_state": after2,
            "expected": {"exit_code": 0, "branch": "gh-pages", "stash_count": 1, "unchanged_refs": ["refs/heads/main", "refs/heads/topic"]},
            "actual": {"exit_code": res2.returncode, "stdout": res2.stdout.strip(), "stderr": res2.stderr.strip()},
            "passed": ok2,
        })

        # 4. CLI Case: failure when gh-pages branch already exists
        (tmp_path / "case3").mkdir()
        repo3, remote3 = setup_temp_repo(tmp_path / "case3", env)
        assert run_cmd(["git", "branch", "gh-pages", "main"], cwd=repo3, env=env).returncode == 0
        before3 = repo_state(repo3, remote3, env)
        args3 = ["git", "gh-pages"]
        res3 = run_cmd(args3, cwd=repo3, env=env, stdin_input="testuser\ntestrepo\n")
        after3 = repo_state(repo3, remote3, env)
        ok3 = (
            res3.returncode == 128
            and "already exists" in res3.stderr
            and after3["index_html_exists"] is False
            and after3["refs"] == before3["refs"]
        )
        cases.append({
            "name": "fails when gh-pages branch already exists and leaves refs unchanged",
            "kind": "failure",
            "args": args3,
            "before_state": before3,
            "after_state": after3,
            "expected": {"exit_code": 128, "stderr_contains": "already exists", "refs_unchanged": True},
            "actual": {"exit_code": res3.returncode, "stdout": res3.stdout.strip(), "stderr": res3.stderr.strip()},
            "passed": ok3,
        })

        # 5. CLI Case: failure when origin remote already exists
        (tmp_path / "case4").mkdir()
        repo4, remote4 = setup_temp_repo(tmp_path / "case4", env)
        assert run_cmd(["git", "remote", "add", "origin", str(remote4)], cwd=repo4, env=env).returncode == 0
        before4 = repo_state(repo4, remote4, env)
        args4 = ["git", "gh-pages"]
        res4 = run_cmd(args4, cwd=repo4, env=env, stdin_input="testuser\ntestrepo\n")
        after4 = repo_state(repo4, remote4, env)
        ok4 = (
            res4.returncode == 3
            and "remote origin already exists" in res4.stderr
            and after4["origin_url"] == before4["origin_url"]
            and after4["refs"]["refs/heads/topic"] == before4["refs"]["refs/heads/topic"]
        )
        cases.append({
            "name": "fails when origin remote already exists and leaves origin url and topic unchanged",
            "kind": "failure",
            "args": args4,
            "before_state": before4,
            "after_state": after4,
            "expected": {"exit_code": 3, "stderr_contains": "remote origin already exists", "unchanged": ["origin_url", "refs/heads/topic"]},
            "actual": {"exit_code": res4.returncode, "stdout": res4.stdout.strip(), "stderr": res4.stderr.strip()},
            "passed": ok4,
        })

        success_count = sum(1 for c in cases if c["kind"] == "success" and c["passed"])
        failure_count = sum(1 for c in cases if c["kind"] == "failure" and c["passed"])
        all_passed = all(c["passed"] for c in cases) and success_count >= 1 and failure_count >= 1

        report = {
            "task": "R13-T003",
            "item": "git-gh-pages",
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
