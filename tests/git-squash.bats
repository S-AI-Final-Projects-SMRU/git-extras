# shellcheck shell=bash

source "$BATS_TEST_DIRNAME/test_util.sh"

setup_file() {
	test_util.setup_file
	test_util.install_command squash
}

setup() {
	test_util.cd_test

	test_util.git_init
	printf '%s\n' 'a' > file
	printf '%s\n' 'a' > other
	git add .
	git commit -m "Initial commit"
	git checkout -b feature
	printf '%s\n' 'b' >> file
	git commit -am "b"
	printf '%s\n' 'c' >> file
	git commit -am "c"
	printf '%s\n' 'not ready' >> other
}

@test "squashing a branch does not commit unstaged changes" {
	git checkout main
	run git squash feature "squashed"
	assert_success

	run git diff --name-only
	assert_output 'other'
	run git show --name-only --format= HEAD
	assert_output 'file'
}

@test "squashing commits on the current branch does not commit unstaged changes" {
	run git squash HEAD~2 "squashed"
	assert_success

	run git diff --name-only
	assert_output 'other'
	run git show --name-only --format= HEAD
	assert_output 'file'
}

@test "squashing a branch without a commit message leaves changes staged" {
	git checkout main
	run git squash feature
	assert_success

	run git rev-list --count HEAD
	assert_output '1'
	run git diff --cached --name-only
	assert_output 'file'
	run git diff --name-only
	assert_output 'other'
}

@test "squashing a branch with --squash-msg concatenates commit messages" {
	git checkout main
	run git squash --squash-msg feature
	assert_success

	run git rev-list --count HEAD
	assert_output '2'
	run git log -1 --format=%B
	assert_output --partial 'b'
	assert_output --partial 'c'
}

@test "squashing commits on the current branch with --squash-msg concatenates commit messages" {
	run git squash --squash-msg HEAD~2
	assert_success

	run git rev-list --count HEAD
	assert_output '2'
	run git log -1 --format=%B
	assert_output --partial 'b'
	assert_output --partial 'c'
}

@test "fails when no source branch or commit reference is given" {
	run git squash
	assert_failure 1
	assert_output 'Source branch or commit reference required.'

	run git rev-list --count HEAD
	assert_output '3'
}

@test "fails when source branch or commit reference does not exist" {
	run git squash nonexistent-branch
	assert_failure 1
	assert_output 'Source branch or commit reference required.'

	run git rev-list --count HEAD
	assert_output '3'
}

@test "fails when --squash-msg and a commit message are both given" {
	run git squash --squash-msg feature "explicit msg"
	assert_failure 1
	assert_output 'When commit message is given, --squash-msg is not allowed.'

	run git rev-list --count HEAD
	assert_output '3'
}

@test "fails when commit reference is not on the current branch" {
	local topic_sha
	topic_sha=$(git rev-parse feature)
	git checkout main

	run git squash "$topic_sha"
	assert_failure 1
	assert_output 'Source branch or commit reference required.'

	run git rev-list --count HEAD
	assert_output '1'
}

@test "aborts when squashing the default branch is declined" {
	run bash -c 'printf "n\n" | git squash main'
	assert_failure 1
	assert_output --partial 'Exiting'

	run git rev-list --count HEAD
	assert_output '3'
}
