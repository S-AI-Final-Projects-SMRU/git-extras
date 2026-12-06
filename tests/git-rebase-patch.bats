# shellcheck shell=bash

source "$BATS_TEST_DIRNAME/test_util.sh"

setup_file() {
	test_util.setup_file
	test_util.install_command rebase-patch
}

setup() {
	test_util.cd_test

	test_util.git_init
	printf '%s\n' 'line1' 'line2' 'line3' 'line4' 'line5' > file
	printf '%s\n' 'other1' > other
	git add file other
	git commit -m "Commit A"

	# Create a patch against Commit A modifying line1 (context includes line2-line4)
	printf '%s\n' 'patched1' 'line2' 'line3' 'line4' 'line5' > file
	git diff > ../a.patch
	git checkout -- file

	# Commit B modifies line4 so a.patch context fails on Commit B/C,
	# but 3-way cherry-pick from Commit A onto Commit C merges cleanly
	printf '%s\n' 'line1' 'line2' 'line3' 'changed4' 'line5' > file
	git commit -am "Commit B"

	# Commit C modifies other
	printf '%s\n' 'other2' > other
	git commit -am "Commit C"
}

@test "applies a patch against an earlier commit onto HEAD" {
	run git rebase-patch ../a.patch
	assert_success
	assert_output --partial "Patch applied to"

	run git rev-list --count HEAD
	assert_output '4'
	run git log -1 --format=%s
	assert_output '../a.patch'
	run cat file
	assert_output $'patched1\nline2\nline3\nchanged4\nline5'
}

@test "warns on dirty work tree and still rebases the patch" {
	printf '%s\n' 'dirty' > other

	run git rebase-patch ../a.patch
	assert_success
	assert_output --partial "WARNING (dirty work tree):"

	run git rev-list --count HEAD
	assert_output '4'
}

@test "warns on dirty index before attempting cherry-pick" {
	printf '%s\n' 'staged' > other
	git add other

	run git rebase-patch ../a.patch
	assert_failure 128
	assert_output --partial "WARNING (dirty index):"

	run git rev-list --count HEAD
	assert_output '3'
}

@test "fails when no patch argument is provided" {
	run git rebase-patch
	assert_failure 128

	run git rev-list --count HEAD
	assert_output '3'
}

@test "fails when patch file does not exist" {
	run git rebase-patch ../missing.patch
	assert_failure 128

	run git rev-list --count HEAD
	assert_output '3'
}

@test "fails when no commit in history matches the patch" {
	printf '%s\n' '--- a/nonexistent' '+++ b/nonexistent' '@@ -1 +1 @@' '-foo' '+bar' > ../bad.patch

	run git rebase-patch ../bad.patch
	assert_failure 1
	assert_output --partial "Failed to find a commit the patch applies to."

	run git rev-list --count HEAD
	assert_output '3'
}
