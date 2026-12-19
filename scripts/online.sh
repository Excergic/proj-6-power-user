#!/usr/bin/env bash
# Put the fleet relay online for Grok Bot, or take it offline.
#   scripts/online.sh up      start the relay (127.0.0.1:8787) and an ngrok HTTPS tunnel to it
#   scripts/online.sh status  show both processes and the public URL
#   scripts/online.sh down    stop both
# The relay keeps its bearer token and approval rules; the tunnel only makes it reachable.
# Logs and pids live in ~/fleet/online (outside the repo). The token is never printed here.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
HOME_DIR="${FLEET_HOME:-$HOME/fleet}"
DIR="$HOME_DIR/online"
PORT="${FLEET_RELAY_PORT:-8787}"
mkdir -p "$DIR"

alive() { [ -f "$DIR/$1.pid" ] && kill -0 "$(cat "$DIR/$1.pid")" 2>/dev/null; }

public_url() {  # ngrok's local API lists the tunnel; it only listens on localhost
  curl -s --max-time 3 http://127.0.0.1:4040/api/tunnels |
    python3 -c 'import json,sys; t=json.load(sys.stdin).get("tunnels",[]); print(next((x["public_url"] for x in t if x["public_url"].startswith("https")), ""))' 2>/dev/null || true
}

case "${1:-status}" in
  up)
    command -v ngrok >/dev/null || { echo "ngrok not found (brew install ngrok)"; exit 1; }
    if ! alive relay; then
      nohup "$ROOT/bin/fleet" relay --host 127.0.0.1 --port "$PORT" >>"$DIR/relay.log" 2>&1 &
      echo $! >"$DIR/relay.pid"
    fi
    for _ in $(seq 1 20); do curl -s --max-time 1 "http://127.0.0.1:$PORT/health" >/dev/null && break; sleep 0.5; done
    curl -s --max-time 2 "http://127.0.0.1:$PORT/health" >/dev/null || { echo "relay did not start; see $DIR/relay.log"; exit 1; }
    if ! alive tunnel; then
      nohup ngrok http "$PORT" --log stdout --log-format logfmt >>"$DIR/tunnel.log" 2>&1 &
      echo $! >"$DIR/tunnel.pid"
    fi
    url=""; for _ in $(seq 1 30); do url="$(public_url)"; [ -n "$url" ] && break; sleep 1; done
    [ -n "$url" ] || { echo "tunnel did not come up; see $DIR/tunnel.log"; exit 1; }
    echo "$url" >"$DIR/url"
    echo "relay   pid $(cat "$DIR/relay.pid")  http://127.0.0.1:$PORT"
    echo "tunnel  pid $(cat "$DIR/tunnel.pid")  $url"
    echo "Grok Bot connector URL: $url/mcp   (header Authorization: Bearer <bin/fleet token print>)"
    ;;
  status)
    for p in relay tunnel; do
      if alive "$p"; then echo "$p   up (pid $(cat "$DIR/$p.pid"))"; else echo "$p   down"; fi
    done
    url="$(public_url)"; echo "public  ${url:-none}"
    ;;
  down)
    for p in tunnel relay; do
      if alive "$p"; then kill "$(cat "$DIR/$p.pid")" && echo "stopped $p"; fi
      rm -f "$DIR/$p.pid"
    done
    rm -f "$DIR/url"
    ;;
  *) echo "usage: $0 up|status|down"; exit 2 ;;
esac
