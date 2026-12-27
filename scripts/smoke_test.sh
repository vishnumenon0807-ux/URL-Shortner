#!/usr/bin/env bash
# Smoke test: checks a running Shorty works end to end, the way a visitor uses it.
#
#   ./scripts/smoke_test.sh                        # http://localhost:8000
#   ./scripts/smoke_test.sh http://localhost:8000  # any address
#
# Used by the CI pipeline after starting the app with Docker Compose and on
# a Kubernetes (kind) cluster. Exits non-zero on the first failure.
# Needs: bash, curl, python3.

set -euo pipefail

BASE="${1:-http://localhost:8000}"
BASE="${BASE%/}"
WORK="$(mktemp -d)"
COOKIES="$WORK/cookies.txt"
trap 'rm -rf "$WORK"' EXIT

RUN_ID="$(date +%s)$RANDOM"
EMAIL="smoke-$RUN_ID@example.com"
CODE="smoke-$RUN_ID"
TARGET="https://example.com/smoke-test?id=$RUN_ID"

pass() { echo "  ok    $1"; }
fail() { echo "  FAIL  $1" >&2; exit 1; }

# Read one field from a JSON file: json_field file.json key
json_field() { python3 -c 'import json,sys; v=json.load(open(sys.argv[1])); print("" if v is None else v.get(sys.argv[2], ""))' "$1" "$2"; }

# status METHOD PATH [extra curl args...]  -> prints the HTTP status, body saved in $WORK/body
status() {
  local method="$1" path="$2"; shift 2
  curl -s -o "$WORK/body" -w '%{http_code}' -X "$method" -b "$COOKIES" -c "$COOKIES" "$@" "$BASE$path"
}

echo "Smoke testing $BASE"

# 1. Wait for it to come up (containers and pods can take a little while).
for i in $(seq 1 30); do
  if curl -sf "$BASE/health" -o "$WORK/body"; then break; fi
  [ "$i" = 30 ] && fail "/health never answered after 60s"
  sleep 2
done
grep -q '"ok"' "$WORK/body" && pass "/health says ok" || fail "/health body: $(cat "$WORK/body")"

# 2. Pages and static files (served by nginx in Docker/Kubernetes).
[ "$(status GET /)" = 200 ] && grep -q "make it short" "$WORK/body" && pass "home page loads" || fail "home page"
[ "$(status GET /static/style.css)" = 200 ] && pass "stylesheet loads" || fail "stylesheet"
[ "$(status GET /signin)" = 200 ] && pass "sign-in page loads" || fail "sign-in page"

# 3. Sign up (also signs you in).
code=$(status POST /api/auth/signup -H 'Content-Type: application/json' \
  -d "{\"name\":\"Smoke Test\",\"email\":\"$EMAIL\",\"password\":\"smoke-test-password\"}")
[ "$code" = 201 ] && pass "sign up" || fail "sign up returned $code: $(cat "$WORK/body")"

status GET /api/auth/me >/dev/null
[ "$(json_field "$WORK/body" email)" = "$EMAIL" ] && pass "signed in as $EMAIL" || fail "/api/auth/me: $(cat "$WORK/body")"

# 4. Shorten a link.
code=$(status POST /api/links -H 'Content-Type: application/json' \
  -d "{\"url\":\"$TARGET\",\"custom_code\":\"$CODE\"}")
[ "$code" = 201 ] && pass "shorten a link" || fail "shorten returned $code: $(cat "$WORK/body")"
short_url=$(json_field "$WORK/body" short_url)
[ "$short_url" = "$BASE/$CODE" ] && pass "short link is $short_url" || fail "short_url was $short_url, expected $BASE/$CODE"

# 5. Follow it (don't actually go to example.com, just check the redirect).
code=$(curl -s -o /dev/null -w '%{http_code} %{redirect_url}' "$BASE/$CODE")
[ "$code" = "302 $TARGET" ] && pass "short link redirects to the original" || fail "redirect was: $code"

# 6. The click was counted and the link is on the account.
status GET /api/me/stats >/dev/null
[ "$(json_field "$WORK/body" clicks)" = 1 ] && pass "click counted" || fail "stats: $(cat "$WORK/body")"
[ "$(status GET /profile)" = 200 ] && pass "profile page loads when signed in" || fail "profile page"

# 7. Unknown short link gives the friendly 404 page.
[ "$(status GET /no-such-link-$RUN_ID)" = 404 ] && grep -q "doesn't exist" "$WORK/body" && pass "unknown link gives 404 page" || fail "404 page"

# 8. Clean up: delete the link, log out.
[ "$(status DELETE "/api/links/$CODE")" = 204 ] && pass "delete the link" || fail "delete"
[ "$(status POST /api/auth/logout)" = 204 ] && pass "log out" || fail "log out"
status GET /api/auth/me >/dev/null
[ "$(cat "$WORK/body")" = "null" ] && pass "signed out afterwards" || fail "still signed in: $(cat "$WORK/body")"

echo "All smoke tests passed."
