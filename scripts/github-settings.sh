#!/usr/bin/env bash
# Settings as code for this repository (see docs/secure-delivery/github-repositories.md).
#   github-settings.sh apply   change GitHub to match this file and .github/rulesets/
#   github-settings.sh check   read GitHub and fail on drift (read-only)
# Needs `gh` logged in as a repository admin.
set -euo pipefail

mode="${1:?usage: github-settings.sh apply|check}"
repo="${GITHUB_REPOSITORY:-$(gh repo view --json nameWithOwner --jq .nameWithOwner)}"
rulesets_dir="$(dirname "$0")/../.github/rulesets"

# The repository settings we want. jq compares them in "check".
want_repo='{
  "visibility": "public",
  "allow_squash_merge": true,
  "allow_merge_commit": false,
  "allow_rebase_merge": false,
  "allow_auto_merge": true,
  "delete_branch_on_merge": true,
  "squash_merge_commit_title": "PR_TITLE",
  "squash_merge_commit_message": "PR_BODY",
  "security_and_analysis": {
    "secret_scanning": { "status": "enabled" },
    "secret_scanning_push_protection": { "status": "enabled" }
  }
}'
# Only GitHub's own actions plus these, each pinned by SHA in the workflows.
want_actions='{
  "github_owned_allowed": true,
  "verified_allowed": false,
  "patterns_allowed": ["googleapis/release-please-action@*", "jdx/mise-action@*", "ossf/scorecard-action@*", "step-security/harden-runner@*"]
}'

# Write call: quiet on success; on failure print GitHub's error body, which
# names the field it rejected (gh writes that body to stdout, not stderr).
write() {
  local out
  if ! out="$(gh api "$@")"; then
    printf '%s\n' "$out" | jq . >&2 2>/dev/null || printf '%s\n' "$out" >&2
    return 1
  fi
}

ruleset_id() {
  local all
  all="$(gh api "repos/$repo/rulesets" 2>/dev/null)" || return 0
  printf '%s' "$all" | jq -r --arg name "$1" '.[] | select(.name == $name) | .id'
}

# Sort rules and status checks so that order does not count as drift.
sort_ruleset='.rules |= (sort_by(.type) | map(if .parameters.required_status_checks
  then .parameters.required_status_checks |= sort_by(.context) else . end))'

# Print every scalar of $1 (wanted JSON) whose value differs in $2 (GitHub's JSON).
# Fields that GitHub adds and we don't set are ignored.
differences() {
  jq -n -c --argjson want "$1" --argjson got "$2" '
    [$want | paths(scalars)] | map(. as $p
      | {setting: ($p | map(tostring) | join(".")), want: ($want | getpath($p)), got: ($got | getpath($p))})
    | map(select(.want != .got)) | .[]'
}

apply() {
  # Visibility first: rulesets, secret scanning and Pages need a public repository on this plan.
  gh repo edit "$repo" --visibility public --accept-visibility-change-consequences
  printf '%s' "$want_repo" | jq 'del(.visibility)' | write --method PATCH "repos/$repo" --input -

  write --method PUT "repos/$repo/vulnerability-alerts"
  write --method PUT "repos/$repo/automated-security-fixes"
  write --method PUT "repos/$repo/private-vulnerability-reporting"
  write --method PUT "repos/$repo/immutable-releases"
  write --method PATCH "repos/$repo/code-scanning/default-setup" -f state=configured -f query_suite=default

  write --method PUT "repos/$repo/actions/permissions" \
    -F enabled=true -f allowed_actions=selected -F sha_pinning_required=true
  printf '%s' "$want_actions" | write --method PUT "repos/$repo/actions/permissions/selected-actions" --input -
  write --method PUT "repos/$repo/actions/permissions/workflow" \
    -f default_workflow_permissions=read -F can_approve_pull_request_reviews=false
  write --method PUT "repos/$repo/actions/permissions/fork-pr-contributor-approval" \
    -f approval_policy=all_external_contributors

  if ! gh api "repos/$repo/pages" >/dev/null 2>&1; then
    write --method POST "repos/$repo/pages" -f build_type=workflow
  fi

  # The release workflow reads the app key from this environment; only main may use it.
  write --method PUT "repos/$repo/environments/release" --input - <<'JSON'
{"deployment_branch_policy": {"protected_branches": false, "custom_branch_policies": true}}
JSON
  if ! gh api "repos/$repo/environments/release/deployment-branch-policies" \
    --jq '.branch_policies[].name' | grep -qx main; then
    write --method POST "repos/$repo/environments/release/deployment-branch-policies" \
      -f name=main -f type=branch
  fi

  # The release app may create v* tags (release-tags ruleset). Its ID is a repository
  # variable, set once when the app is created (docs/delivery/versioning-and-releases.md).
  local app_id
  app_id="$(gh variable get RELEASE_APP_ID --repo "$repo" 2>/dev/null || true)"
  if [ -z "$app_id" ]; then
    echo "warning: variable RELEASE_APP_ID not set; the release app can't create tags" >&2
  fi

  for file in "$rulesets_dir"/*.json; do
    name="$(jq -r .name "$file")"
    id="$(ruleset_id "$name")"
    body="$(jq --arg app "$app_id" 'if .target == "tag" and $app != "" then
      .bypass_actors += [{"actor_id": ($app | tonumber), "actor_type": "Integration", "bypass_mode": "always"}]
      else . end' "$file")"
    if [ -n "$id" ]; then
      printf '%s' "$body" | write --method PUT "repos/$repo/rulesets/$id" --input -
    else
      printf '%s' "$body" | write --method POST "repos/$repo/rulesets" --input -
    fi
    echo "ruleset $name: applied"
  done
}

check() {
  local drift=0 diffs got file name id want
  diffs="$(differences "$want_repo" "$(gh api "repos/$repo")")"
  if [ -n "$diffs" ]; then
    printf 'DRIFT repository %s\n' $diffs >&2
    drift=1
  fi
  diffs="$(differences '{"allowed_actions": "selected", "sha_pinning_required": true}' "$(gh api "repos/$repo/actions/permissions")")"
  if [ -n "$diffs" ]; then
    printf 'DRIFT actions %s\n' $diffs >&2
    drift=1
  fi
  for file in "$rulesets_dir"/*.json; do
    name="$(jq -r .name "$file")"
    id="$(ruleset_id "$name")"
    if [ -z "$id" ]; then
      echo "DRIFT ruleset $name: missing" >&2
      drift=1
      continue
    fi
    want="$(jq -c "del(.bypass_actors) | $sort_ruleset" "$file")"
    got="$(gh api "repos/$repo/rulesets/$id" | jq -c "$sort_ruleset")"
    diffs="$(differences "$want" "$got")"
    if [ -n "$diffs" ]; then
      printf "DRIFT ruleset $name %s\n" $diffs >&2
      drift=1
    fi
  done
  if [ "$drift" -eq 0 ]; then
    echo "github settings: no drift"
  fi
  return "$drift"
}

case "$mode" in
apply) apply ;;
check) check ;;
*)
  echo "usage: github-settings.sh apply|check" >&2
  exit 2
  ;;
esac
