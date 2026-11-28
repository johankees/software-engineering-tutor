#!/usr/bin/env sh
# Usage: [BOT_EMAIL=<bot email>] verify-signatures.sh <base> <head>
# Fails if any commit in base..head is not signed by a trusted key
# whose principal matches the committer email.
# With BOT_EMAIL set (a bot's PR), a commit also passes if GitHub's web-flow
# key signed it and the bot is its author: GitHub signs the commits that
# Dependabot and GitHub Apps make through its API. A commit that someone
# else rewrote (a rebase, "Update branch" with rebase) still fails.
# Explained in docs/secure-delivery/signed-commits.md.
set -eu
base="$1" head="$2"
bot="${BOT_EMAIL:-}"
# GitHub's web-flow signing key since 2024-01-16 (https://github.com/web-flow.gpg).
web_flow="${WEB_FLOW_FINGERPRINT:-968479A1AFF927E37D1A566BB5690EEEBB952194}"
bad=0
commits="$(git rev-list --no-merges "$base..$head")"
for c in $commits; do
  status="$(git log -1 --no-show-signature --format='%G?' "$c")"
  signer="$(git log -1 --no-show-signature --format='%GS' "$c")"
  key="$(git log -1 --no-show-signature --format='%GF' "$c")"
  author="$(git log -1 --no-show-signature --format='%ae' "$c")"
  email="$(git log -1 --no-show-signature --format='%ce' "$c")"
  # G or U: a good signature; U only says the GPG key has no trust level set.
  if [ -n "$bot" ] && [ "$key" = "$web_flow" ] && { [ "$status" = G ] || [ "$status" = U ]; }; then
    if [ "$author" = "$bot" ]; then
      echo "ok   $c web-flow for $bot"
    else
      echo "FAIL $c: signed by web-flow, author is $author, not $bot" >&2
      bad=1
    fi
  elif [ "$status" != "G" ]; then
    echo "FAIL $c: signature status $status" >&2
    bad=1
  elif [ "$signer" != "$email" ]; then
    echo "FAIL $c: signed by $signer, committer is $email" >&2
    bad=1
  else
    echo "ok   $c $signer"
  fi
done
exit "$bad"
