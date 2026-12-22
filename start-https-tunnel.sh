#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"
name=tig-portal-tunnel
network=$(docker inspect -f '{{range $name, $val := .NetworkSettings.Networks}}{{$name}}{{end}}' monitoring-portal)
test -n "$network"
if ! docker inspect "$name" >/dev/null 2>&1; then
  docker run -d --name "$name" --network "$network" --restart unless-stopped \
    --memory 128m --cap-drop ALL --security-opt no-new-privileges:true \
    --log-opt max-size=5m --log-opt max-file=2 \
    cloudflare/cloudflared:latest tunnel --no-autoupdate --protocol http2 --url http://portal:5000 >/dev/null
elif [[ $(docker inspect -f '{{.State.Running}}' "$name") != true ]]; then
  docker start "$name" >/dev/null
fi
for attempt in {1..35}; do
  started=$(docker inspect -f '{{.State.StartedAt}}' "$name")
  url=$(docker logs --since "$started" "$name" 2>&1 | grep -Eo 'https://[a-z0-9-]+\.trycloudflare\.com' | tail -1 || true)
  if [[ -n $url ]] && curl -fsS --max-time 6 "$url/login" 2>/dev/null | grep -q 'name="csrf"'; then
    echo "$url"
    exit 0
  fi
  sleep 2
done
docker logs --tail 12 "$name" 2>&1
exit 1
