# shellcheck shell=bash

source "$BATS_TEST_DIRNAME/test_util.sh"

setup_file() {
	test_util.setup_file
	test_util.install_command gh-pages
}

setup() {
	test_util.cd_test

	mkdir -p remotes/testuser/testrepo.git
	git init --bare --initial-branch main remotes/testuser/testrepo.git

	mkdir repo
	cd repo
	test_util.git_init
	git config --local "url.file://$PWD/../remotes/.insteadOf" "https://github.com/"
	printf '%s\n' 'A' > a.txt
	git add a.txt
	git commit -m "Commit A"

	git checkout -b topic
	printf '%s\n' 'B' > b.txt
	git add b.txt
	git commit -m "Commit B"
	printf '%s\n' 'C' > c.txt
	git add c.txt
	git commit -m "Commit C"
}

@test "creates gh-pages branch with index.html and pushes to origin while leaving main and topic unchanged" {
	local main_before topic_before
	main_before=$(git rev-parse refs/heads/main)
	topic_before=$(git rev-parse refs/heads/topic)

	run bash -c 'printf "testuser\ntestrepo\n" | git gh-pages'
	assert_success
	assert_output --partial "Complete"

	run git rev-parse --abbrev-ref HEAD
	assert_output "gh-pages"
	run cat index.html
	assert_output "My Page"
	run git config --get remote.origin.url
	assert_output "https://github.com/testuser/testrepo.git"
	run git --git-dir=../remotes/testuser/testrepo.git show-ref --verify --quiet refs/heads/gh-pages
	assert_success

	run git rev-parse refs/heads/main
	assert_output "$main_before"
	run git rev-parse refs/heads/topic
	assert_output "$topic_before"
}

@test "stashes uncommitted changes before creating gh-pages" {
	local main_before topic_before
	main_before=$(git rev-parse refs/heads/main)
	topic_before=$(git rev-parse refs/heads/topic)
	printf '%s\n' 'dirty' >> c.txt

	run bash -c 'printf "testuser\ntestrepo\n" | git gh-pages'
	assert_success

	run git stash list
	assert_output --partial "WIP on topic"
	run git rev-parse --abbrev-ref HEAD
	assert_output "gh-pages"
	run cat index.html
	assert_output "My Page"

	run git rev-parse refs/heads/main
	assert_output "$main_before"
	run git rev-parse refs/heads/topic
	assert_output "$topic_before"
}

@test "fails when gh-pages branch already exists and leaves existing refs unchanged" {
	git branch gh-pages main
	local gh_pages_before topic_before
	gh_pages_before=$(git rev-parse refs/heads/gh-pages)
	topic_before=$(git rev-parse refs/heads/topic)

	run bash -c 'printf "testuser\ntestrepo\n" | git gh-pages'
	assert_failure 128
	assert_output --partial "already exists"

	[ ! -f index.html ]
	run git rev-parse refs/heads/gh-pages
	assert_output "$gh_pages_before"
	run git rev-parse refs/heads/topic
	assert_output "$topic_before"
}

@test "fails when origin remote already exists and leaves origin url and topic unchanged" {
	git remote add origin "file://$PWD/../remotes/testuser/testrepo.git"
	local origin_before topic_before
	origin_before=$(git remote get-url origin)
	topic_before=$(git rev-parse refs/heads/topic)

	run bash -c 'printf "testuser\ntestrepo\n" | git gh-pages'
	assert_failure 3
	assert_output --partial "remote origin already exists"

	# git-gh-pages creates and checks out gh-pages before attempting git remote add origin
	run git rev-parse --abbrev-ref HEAD
	assert_output "gh-pages"
	run git remote get-url origin
	assert_output "$origin_before"
	run git rev-parse refs/heads/topic
	assert_output "$topic_before"
}
