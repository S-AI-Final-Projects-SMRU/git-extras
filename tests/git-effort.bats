# shellcheck shell=bash

source "$BATS_TEST_DIRNAME/test_util.sh"

setup_file() {
	test_util.setup_file
	test_util.install_command effort
}

setup() {
	test_util.cd_test

	test_util.git_init
	printf '%s\n' 'a' > 'plain.txt'
	printf '%s\n' 'a' > 'ünï.txt'
	git add .
	git commit -m "Initial commit"
}

@test "lists files with non-ASCII names" {
	run git effort
	assert_success
	assert_output --partial 'ünï.txt'
}

@test "lists files with newlines in their names" {
	printf '%s\n' 'a' > $'new\nline.txt'
	git add .
	git commit -m "Add file with newline"
	run git effort
	assert_success
	assert_output --partial $'new\nline.txt'
}

@test "handles a path containing spaces without splitting arguments" {
	mkdir -p 'dir with spaces'
	printf '%s\n' 'space' > 'dir with spaces/space file.txt'
	printf '%s\n' 'other' > 'unrelated.txt'
	git add .
	git commit -m "Add spaced path and unrelated file"

	run git effort 'dir with spaces/space file.txt'
	assert_success
	assert_output --partial 'dir with spaces/space file.txt'
	refute_output --partial 'unrelated.txt'
}

@test "passes literal wildcard argument without expanding unrelated files" {
	printf '%s\n' 'm1' > 'match_one.txt'
	printf '%s\n' 'm2' > 'match_two.txt'
	printf '%s\n' 'u' > 'unrelated.log'
	git add .
	git commit -m "Add wildcard targets and unrelated file"
	printf '%s\n' 'untracked' > 'match_untracked.txt'

	run git effort 'match_*.txt'
	assert_success
	assert_output --partial 'match_*.txt'
	refute_output --partial 'unrelated.log'
	refute_output --partial 'match_untracked.txt'
}

@test "passes log options after -- without treating them as paths" {
	git checkout -b topic
	printf '%s\n' 't' > 'topic_only.txt'
	git add 'topic_only.txt'
	git commit -m "Topic commit"
	git checkout main

	run git effort 'topic_only.txt' -- --all
	assert_success
	assert_output --partial 'topic_only.txt'
}

@test "fails on unknown option before --" {
	run git effort --unknown
	assert_failure 1
	assert_output --partial 'error: unknown argument --unknown'
}

@test "fails when --above value is not an integer" {
	run git effort --above notanint
	assert_failure 1
	assert_output --partial 'error: argument to --above was not an integer'
}
