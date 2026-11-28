#!/usr/bin/env sh
# Usage: check-pr-title.sh <title>
# Fails unless the title is a Conventional Commits header: type(scope)!: summary.
# Squash merge makes the PR title the commit message on main, and release-please
# reads those messages to pick the next version and write the changelog.
# Explained in docs/delivery/versioning-and-releases.md.
set -eu
title="${1:?usage: check-pr-title.sh <title>}"
types='feat|fix|docs|perf|refactor|test|build|ci|chore|style|revert'
pattern="^($types)(\([a-z0-9][a-z0-9._/-]*\))?!?: [^ ].{0,99}$"
nl='
'
ok=1
case "$title" in
  *"$nl"* | *.) ok=0 ;; # one line only, no final period
esac
if [ "$ok" -eq 1 ] && printf '%s\n' "$title" | grep -Eq "$pattern"; then
  echo "ok: $title"
else
  echo "FAIL: '$title' is not a Conventional Commits header." >&2
  echo "Expected: <type>(<optional scope>)<optional !>: <summary>, at most 100 characters, no final period." >&2
  echo "Types: $(printf '%s' "$types" | tr '|' ' ')" >&2
  exit 1
fi
