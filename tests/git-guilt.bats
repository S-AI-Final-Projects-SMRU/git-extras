# shellcheck shell=bash

source "$BATS_TEST_DIRNAME/test_util.sh"

setup_file() {
	test_util.setup_file
	test_util.install_command guilt
}

setup() {
	test_util.cd_test
	mkdir repo
	cd repo

	test_util.git_init
	printf '%s\n' 'a1' 'a2' 'a3' > file.txt
	git add file.txt
	git -c user.name='Alice' -c user.email='alice@example.com' commit -m "Commit A"

	printf '%s\n' 'b1' 'b2' >> file.txt
	git -c user.name='Bob' -c user.email='bob@example.com' commit -am "Commit B"

	printf '%s\n' 'a4' >> file.txt
	git -c user.name='Alice' -c user.email='alice@example.com' commit -am "Commit C"
}

@test "calculates blame delta between two revisions" {
	run git guilt HEAD~2 HEAD
	assert_failure 1
	assert_output --partial "Bob"
	assert_output --partial "++"
	assert_output --partial "Alice"
	assert_output --partial "+"
}

@test "displays author emails with --email" {
	run git guilt --email HEAD~2 HEAD
	assert_failure 1
	assert_output --partial "bob@example.com"
	assert_output --partial "alice@example.com"
}

@test "ignores whitespace-only changes with --ignore-whitespace" {
	printf '%s\n' 'a1  ' 'a2' 'a3' 'b1' 'b2' 'a4' > file.txt
	git -c user.name='Bob' -c user.email='bob@example.com' commit -am "Whitespace only"

	run git guilt --ignore-whitespace HEAD~1 HEAD
	assert_failure 1
	assert_output ""
}

@test "outputs debug information with --debug" {
	run git guilt --debug HEAD~2 HEAD
	assert_success
	assert_output --partial "git blame file.txt"
}

@test "formats large positive and negative blame deltas with 50-char cap" {
	seq 1 55 > big.txt
	git add big.txt
	git -c user.name='Bob' -c user.email='bob@example.com' commit -m "Add 55 lines"

	run git guilt HEAD~1 HEAD
	assert_failure 1
	assert_output --partial "Bob"
	assert_output --partial "++++++++++++++++++++++++++++++++++++++++++++++(55)"

	seq 1 55 | sed 's/^/x/' > big.txt
	git -c user.name='Alice' -c user.email='alice@example.com' commit -am "Replace 55 lines"

	run git guilt HEAD~1 HEAD
	assert_failure 1
	assert_output --partial "Alice"
	assert_output --partial "++++++++++++++++++++++++++++++++++++++++++++++(55)"
	assert_output --partial "Bob"
	assert_output --partial "---------------------------------------------(-55)"
}

@test "prints usage information with -h" {
	run git guilt -h
	assert_success
	assert_output --partial "Usage: git guilt [<options>] <since> <until>"
}

@test "produces empty output when comparing identical revisions" {
	run git guilt HEAD HEAD
	assert_failure 1
	assert_output ""
}

@test "fails outside of a git repository" {
	cd "$BATS_TEST_TMPDIR"
	run git guilt
	assert_failure 128
	assert_output --partial "Not a git repo!"
}
