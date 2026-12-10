# shellcheck shell=bash

source "$BATS_TEST_DIRNAME/test_util.sh"

setup_file() {
	test_util.setup_file
	test_util.install_command sed
}

setup() {
	test_util.cd_test

	test_util.git_init
	printf '%s\n' 'foo foo' > app.txt
	git add app.txt
	git commit -m "Add app.txt"
}

@test "executes the complete documented usage example" {
	run git sed -c -f g foo bar
	assert_success
	assert_output --partial "replace foo with bar"

	run cat app.txt
	assert_output "bar bar"
	run git log -1 --format=%s
	assert_output "replace foo with bar"
	run git status --short
	assert_output ""
}

@test "replaces pattern without committing when -c is omitted" {
	run git sed foo baz
	assert_success

	run cat app.txt
	assert_output "baz foo"
	run git rev-list --count HEAD
	assert_output "1"
	run git diff --name-only
	assert_output "app.txt"
}

@test "limits replacement to pathspec after --" {
	mkdir -p sub
	printf '%s\n' 'foo' > sub/target.txt
	git add sub/target.txt
	git commit -m "Add sub/target.txt"

	run git sed foo qux -- sub/
	assert_success

	run cat sub/target.txt
	assert_output "qux"
	run cat app.txt
	assert_output "foo foo"
}

@test "fails with --commit when working tree has uncommitted changes" {
	printf '%s\n' 'dirty' >> app.txt

	run git sed --commit foo bar
	assert_failure 1
	assert_output --partial "you need to commit your changes before running with --commit"

	run git rev-list --count HEAD
	assert_output "1"
}

@test "fails when --flags is missing its argument" {
	run git sed --flags
	assert_failure 1
	assert_output --partial "missing argument for --flags"
}

@test "fails on unknown flag" {
	run git sed --unknown foo bar
	assert_failure 1
	assert_output --partial "unknown flag: --unknown"
}

@test "prints usage and exits 0 with -h" {
	run git sed -h
	assert_success
	assert_output --partial "usage: git sed"
}
