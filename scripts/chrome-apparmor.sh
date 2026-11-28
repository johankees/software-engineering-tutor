#!/usr/bin/env sh
# Let the headless Chrome in .cache/browsers create user namespaces.
#
# Ubuntu 23.10+ (and the GitHub ubuntu-latest runner) block unprivileged user
# namespaces with AppArmor, and Chrome needs them for its sandbox. Ubuntu
# ships a profile like this one for /opt/google/chrome/chrome; this adds the
# same for the Chrome build that scripts/render_mermaid.mjs downloads, so it
# runs with its sandbox on (no --no-sandbox).
#
# Usage: sudo sh scripts/chrome-apparmor.sh [repo-root]
set -eu

root="$(cd "${1:-.}" && pwd)"
binary="$root/.cache/browsers/chrome-headless-shell/*/chrome-headless-shell-linux64/chrome-headless-shell"
case "$root" in
  *[!A-Za-z0-9/._-]*)
    echo "chrome-apparmor: unsupported characters in path: $root" >&2
    exit 1
    ;;
esac

cat >/etc/apparmor.d/software-engineering-tutor-chrome <<EOF
abi <abi/4.0>,
include <tunables/global>

profile software-engineering-tutor-chrome $binary flags=(unconfined) {
  userns,
}
EOF
apparmor_parser --replace /etc/apparmor.d/software-engineering-tutor-chrome
echo "chrome-apparmor: user namespaces allowed for $binary"
