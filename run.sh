#!/usr/bin/env sh
# Build and (re)start the bot in a container.
#
# Changes from the original one-liner:
#   --env-file          config is no longer baked into the image
#   named volume        replaces "./data", which is also a podman-ism
#   -d --restart        survives the shell exiting, and a host reboot
#   key via env var     the key never enters the image and needs no mount
set -eu

cd "$(dirname "$0")"

NAME=registration_bot
VOLUME=registration_bot_data

if [ ! -f .env ]; then
    echo "error: .env is missing (copy .env.example and fill it in)" >&2
    exit 1
fi
if [ ! -f service-account.json ]; then
    echo "error: service-account.json is missing" >&2
    echo "       download the key from Google Cloud Console and save it here" >&2
    exit 1
fi

docker build -t "$NAME" .

# Replace any previous container. --rm cannot be combined with --restart
# ("conflicting options"), so the old one is removed explicitly instead.
if [ -n "$(docker ps -aq --filter "name=^${NAME}\$")" ]; then
    echo "removing the previous container"
    docker rm -f "$NAME" > /dev/null
fi

# data/ is a named volume, not a bind mount. The image runs as an unprivileged
# user, and a host-owned bind mount is unwritable to it either way: under
# rootless Docker the host user maps to container uid 0, and under a root daemon
# the host directory ends up owned by root. The failure surfaces late, as a
# PermissionError while saving the texts mirror. A named volume is owned by the
# container user and works under both.
#
# To inspect it:
#   docker run --rm -v registration_bot_data:/d alpine ls -la /d
#   docker cp registration_bot:/app/data/students.csv .
#
# The key is passed base64-encoded in an env var rather than bind-mounted, so it
# stays 0600 on disk, never enters the image, and does not depend on uid mapping.
SERVICE_ACCOUNT_JSON_B64="$(base64 -w0 service-account.json)"
export SERVICE_ACCOUNT_JSON_B64

docker run \
    --detach \
    --name "$NAME" \
    --env-file .env \
    --env SERVICE_ACCOUNT_JSON_B64 \
    --restart unless-stopped \
    --sysctl net.ipv6.conf.all.disable_ipv6=1 \
    -v "$VOLUME:/app/data" \
    "$NAME" > /dev/null

echo "started. follow the log with:"
echo "  docker logs -f $NAME"
