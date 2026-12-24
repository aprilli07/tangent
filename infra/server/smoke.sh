#!/bin/bash
# Checks a running server from outside (`make server-check`): pages, API, HTTPS, headers and what must be closed.
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1
setting() { sed -n "s/^$1=//p" .env.server; }
host=$(setting SITE_ADDRESS) http=$(setting HTTP_PORT) https=$(setting HTTPS_PORT)
site="https://$host:${https:-443}" bad=0
[ "$host" = localhost ] && insecure=-k || insecure=   # its certificate is home-made
get() { curl -s $insecure -m 20 "$@"; }
check() { [ $# = 3 ] || { echo "FAIL  $1: broken check"; bad=1; return; }; if [ "$2" = "$3" ]; then echo "ok    $1"; else echo "FAIL  $1: expected $3, got $2"; bad=1; fi; }
code() { get -o /dev/null -w '%{http_code}' "$@"; }

check "start page" "$(get "$site/" | grep -c '<title>Tangent')" 1
check "a page inside the app" "$(code "$site/privacy")" 200
check "a missing script is not a page" "$(code "$site/_expo/static/none.js")" 404
check "health" "$(get "$site/health" | grep -c '"UP"')" 1
check "topic search" "$(code "$site/api/concepts/search?q=silk")" 200
check "an account needs a sign-in" "$(code "$site/api/me")" 401
event='{"events":[{"eventId":"'$(uuidgen)'","type":"feed_view","occurredAt":"'$(date -u +%Y-%m-%dT%H:%M:%SZ)'"}]}'
sent=$(code "$site/api/events" -H "Origin: $site" -H 'Content-Type: application/json' -d "$event")
check "sending events" "$sent" 202
check "a huge request" "$(head -c 300000 /dev/zero | code "$site/api/events" -H 'Content-Type: application/json' --data-binary @-)" 413
check "other sites get no access" "$(get -D - -o /dev/null -H 'Origin: http://localhost:8081' "$site/api/feed" | grep -ci access-control-allow-origin)" 0
check "http goes to https" "$(code "http://$host:${http:-80}/")" 308
check "security headers" "$(get -D - -o /dev/null "$site/" | grep -ciE '^(strict-transport|content-security|x-content-type)')" 3
open=$(docker ps --filter label=com.docker.compose.project=tangent-server --format '{{.Names}} {{.Ports}}' | grep -- '->' | grep -vc '^tangent-server-web')
check "only the web server is reachable" "$open" 0
exit $bad
