# shellcheck shell=bash

source "$BATS_TEST_DIRNAME/test_util.sh"

setup_file() {
	test_util.setup_file
	test_util.install_command ignore-io
}

setup() {
	test_util.cd_test

	export XDG_CACHE_HOME="$BATS_TEST_TMPDIR/cache"
	mkdir -p "$XDG_CACHE_HOME/git-extras"
	printf '%s\n' 'Global/Vim' 'Node' 'Python' > "$XDG_CACHE_HOME/git-extras/gi_list"

	# Stub curl so all template fetches stay offline and deterministic
	mkdir -p "$BATS_TEST_TMPDIR/stub_bin"
	cat > "$BATS_TEST_TMPDIR/stub_bin/curl" <<'EOF'
#!/usr/bin/env bash
url="${*: -1}"
case "$url" in
	*Python.gitignore)
		printf '%s\n' '### Python ###' '*.pyc' '__pycache__/'
		;;
	*Vim.gitignore)
		printf '%s\n' '### Vim ###' '*.swp'
		;;
	*Node.gitignore)
		printf '%s\n' '### Node ###' 'node_modules/'
		;;
	*)
		exit 22
		;;
esac
EOF
	chmod +x "$BATS_TEST_TMPDIR/stub_bin/curl"
	PATH="$BATS_TEST_TMPDIR/stub_bin:$PATH"

	test_util.git_init
	printf '%s\n' 'initial' > .gitignore
	git add .gitignore
	git commit -m "Commit A"
}

@test "unknown template fails with exit 1 and diagnostic, then corrected invocation succeeds" {
	run git ignore-io --replace pythn
	assert_failure 1
	assert_output --partial "Template not found: pythn"
	assert_output --partial "--search"

	run cat .gitignore
	assert_output "initial"

	run git ignore-io --search Py
	assert_success
	assert_output "Python"

	run git ignore-io --replace Python
	assert_success

	run cat .gitignore
	assert_output --partial "### Python ###"
	assert_output --partial "__pycache__/"
}

@test "--append adds template content to existing .gitignore" {
	run git ignore-io --append vim
	assert_success

	run cat .gitignore
	assert_output --partial "initial"
	assert_output --partial "### Vim ###"
}

@test "--list-in-table and --list-alphabetically list cached templates" {
	run git ignore-io --list-in-table
	assert_success
	assert_output --partial "Python"
	assert_output --partial "Node"

	run git ignore-io --list-alphabetically
	assert_success
	assert_output --partial "Global/Vim"
	assert_output --partial "Python"
}

@test "fails when cache update cannot reach remote" {
	rm -f "$XDG_CACHE_HOME/git-extras/gi_list"

	run git ignore-io --update-list
	assert_failure 1
	assert_output --partial "Unable to update gitignore template list"
}
