# shellcheck shell=bash

source "$BATS_TEST_DIRNAME/test_util.sh"
bats_require_minimum_version 1.5.0

setup_file() {
	test_util.setup_file
	test_util.install_command undo
}

setup() {
	test_util.cd_test

	test_util.git_init
	printf '%s\n' 'A' > file.txt
	git add file.txt
	git commit -m "Commit A"

	printf '%s\n' 'B' >> file.txt
	git commit -am "Commit B"

	printf '%s\n' 'C' >> file.txt
	git commit -am "Commit C"
}

@test "default undo soft-resets the latest commit and keeps changes staged" {
	run git undo
	assert_success

	run git rev-list --count HEAD
	assert_output '2'
	run git log -1 --format=%s
	assert_output 'Commit B'
	run git diff --cached --name-only
	assert_output 'file.txt'
}

@test "--soft with count rolls back N commits and unstages changes" {
	run git undo --soft 2
	assert_success

	run git rev-list --count HEAD
	assert_output '1'
	run git log -1 --format=%s
	assert_output 'Commit A'
	run git diff --cached --name-only
	assert_output ''
	run git diff --name-only
	assert_output 'file.txt'
}

@test "--hard removes the latest commit and discards changes" {
	run git undo --hard
	assert_success

	run git rev-list --count HEAD
	assert_output '2'
	run git log -1 --format=%s
	assert_output 'Commit B'
	run git status --short
	assert_output ''
}

@test "-h aborts without modifying HEAD when declined" {
	run bash -c 'printf "n\n" | git undo -h'
	assert_success

	run git rev-list --count HEAD
	assert_output '3'
	run git log -1 --format=%s
	assert_output 'Commit C'
}

@test "invokes expected git reset command using a stubbed git binary" {
	local stub_bin="$BATS_TEST_TMPDIR/stub_bin"
	local log_file="$BATS_TEST_TMPDIR/stub_git.log"
	mkdir -p "$stub_bin"
	cat > "$stub_bin/git" <<EOF
#!/usr/bin/env bash
printf '%s\n' "\$*" >> "$log_file"
if [ "\$1" = "rev-parse" ] && [ "\$2" = "--git-dir" ]; then
  echo ".git"
  exit 0
fi
if [ "\$1" = "rev-parse" ] && [ "\$2" = "--short" ]; then
  echo "abc1234"
  exit 0
fi
if [ "\$1" = "rev-list" ] && [ "\$2" = "--count" ]; then
  echo "3"
  exit 0
fi
exit 0
EOF
	chmod +x "$stub_bin/git"

	run env PATH="$stub_bin:$PATH" "$BATS_FILE_TMPDIR/bin/git-undo" --hard
	assert_success

	run grep -Fx 'reset --hard HEAD~1' "$log_file"
	assert_success
}

@test "fails when required git dependency is missing from PATH" {
	local empty_bin="$BATS_TEST_TMPDIR/empty_bin"
	mkdir -p "$empty_bin"

	run -127 env PATH="$empty_bin" /bin/bash "$BATS_TEST_DIRNAME/../bin/git-undo"
	assert_failure 127
	assert_output "git: command not found"
}

@test "fails in an empty repository with no commits" {
	mkdir empty_repo
	cd empty_repo
	test_util.git_init

	run git undo
	assert_failure 128
	assert_output --partial "Not git commit found!"
}

@test "fails on invalid parameter or invalid count without changing HEAD" {
	run git undo --unknown
	assert_failure 1
	assert_output --partial "Invalid parameter: --unknown"

	run git undo --hard 0
	assert_failure 1
	assert_output --partial "Invalid undo count: 0"

	run git rev-list --count HEAD
	assert_output '3'
}

@test "refuses to undo more commits than exist or hard-undo all commits" {
	run git undo 99
	assert_success
	assert_output "Only 3 commits, cannot undo 99"

	run git undo --hard 3
	assert_success
	assert_output "Cannot hard undo all commits"

	run git rev-list --count HEAD
	assert_output '3'
}
