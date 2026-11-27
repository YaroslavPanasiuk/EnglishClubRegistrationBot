#!/usr/bin/env sh
# Build and (re)start the configuration web UI.
#
# It is not published on a host port: Caddy reaches it over a shared Docker
# network, so the only way in is through the reverse proxy with TLS.
set -eu

cd "$(dirname "$0")"

NAME=registration_config
VOLUME=registration_bot_data

# Join whichever network the reverse proxy is already on, so it can reach this
# container by name. Override with WEB_NETWORK if there is no caddy container.
NETWORK="${WEB_NETWORK:-$(docker inspect caddy \
    --format '{{range $k, $v := .NetworkSettings.Networks}}{{$k}}{{"\n"}}{{end}}' \
    2>/dev/null | head -1)}"
NETWORK="${NETWORK:-registration_web}"

if [ ! -f .env ]; then
    echo "error: .env is missing" >&2
    exit 1
fi
if [ -z "${BOT_USERNAME:-}" ] && ! grep -q '^BOT_USERNAME=' .env; then
    echo "error: BOT_USERNAME is not set in .env" >&2
    echo "       the Telegram login button cannot render without it" >&2
    exit 1
fi

docker network inspect "$NETWORK" > /dev/null 2>&1 || docker network create "$NETWORK"

docker build -f Dockerfile.web -t "$NAME" .

if [ -n "$(docker ps -aq --filter "name=^${NAME}\$")" ]; then
    echo "removing the previous container"
    docker rm -f "$NAME" > /dev/null
fi

docker run \
    --detach \
    --name "$NAME" \
    --env-file .env \
    --restart unless-stopped \
    --network "$NETWORK" \
    -v "$VOLUME:/app/data" \
    "$NAME" > /dev/null

echo "started on the '$NETWORK' network as '$NAME:8000'."
echo "Add to the Caddyfile, then reload Caddy:"
echo "  englishclub.yarosiuk.duckdns.org {"
echo "      reverse_proxy $NAME:8000"
echo "  }"
