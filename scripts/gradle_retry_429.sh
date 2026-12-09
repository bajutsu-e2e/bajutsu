#!/usr/bin/env bash
# Run a Gradle command, retrying only when Maven Central (or another repository) answers
# "429 Too Many Requests".
#
# Shared CI runner IPs are rate limited by repo.maven.apache.org, and a cold dependency or plugin
# resolution then fails the whole build with `Received status code 429 from server`. The failure
# is transient and says nothing about the code under test, so a bounded wait-and-retry is the
# honest fix. The default budget (6 attempts, 60s * n between them, about 15 minutes of waiting on
# top of Gradle's own per-attempt retries) is sized to outlast the throttle window seen in CI
# (issue #2887), where the earlier 4 x 30s budget gave up first. Any other failure is returned at once, never retried, so a real build error is not
# masked or slowed down.
#
# Usage: gradle_retry_429.sh <command> [args...]    e.g. gradle_retry_429.sh ./gradlew :compose:assembleA11yDebug
set -uo pipefail

if [[ "$#" -eq 0 ]]; then
  echo "gradle_retry_429: usage: gradle_retry_429.sh <command> [args...]" >&2
  exit 2
fi

attempts="${GRADLE_429_ATTEMPTS:-6}"
if [[ "$attempts" -lt 1 ]]; then
  echo "gradle_retry_429: GRADLE_429_ATTEMPTS must be >= 1 (got '$attempts')" >&2
  exit 2
fi
delay="${GRADLE_429_BACKOFF_SECONDS:-60}"
log="$(mktemp)"
trap 'rm -f "$log"' EXIT

for ((n = 1; n <= attempts; n++)); do
  "$@" 2>&1 | tee "$log"
  rc="${PIPESTATUS[0]}"
  if [[ "$rc" -eq 0 ]]; then
    exit 0
  fi
  if ! grep -q "Received status code 429" "$log" || [[ "$n" -eq "$attempts" ]]; then
    exit "$rc"
  fi
  wait_s=$((delay * n))
  echo "gradle_retry_429: attempt $n/$attempts hit HTTP 429; retrying in ${wait_s}s" >&2
  sleep "$wait_s"
done
