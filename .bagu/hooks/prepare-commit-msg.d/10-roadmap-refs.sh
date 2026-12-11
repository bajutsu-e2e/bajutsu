#!/bin/bash
# Stamp `Refs: BE-NNNN` from the branch name (`claude/be-0305-<slug>`), so `git blame` on a line
# leads to the roadmap item it belongs to. Merge and squash messages are about other commits, and a
# still-empty message would take the trailer as its subject, which the commit-msg check then rejects.
# `git commit --no-verify` does not skip this hook; delete the trailer in the editor for a one-off.
set -euo pipefail

msg_file=$1
msg_source=${2-}

case "$msg_source" in
merge | squash) exit 0 ;;
esac

branch=$(git symbolic-ref --quiet --short HEAD) || exit 0
# The id must sit on a name boundary: a bare `be` would also match inside "describe-1234".
[[ $branch =~ (^|[/_-])[Bb][Ee]-?([0-9]{4})([^0-9]|$) ]] || exit 0
grep -qEv '^(#|[[:space:]]*$)' "$msg_file" || exit 0

git interpret-trailers --in-place --if-exists doNothing --trailer "Refs: BE-${BASH_REMATCH[2]}" "$msg_file"
