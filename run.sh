#!/usr/bin/env sh
# Build and run the bot.
#
# Changes from the original one-liner:
#   --env-file          config is no longer baked into the image
#   named volume        replaces "./data", which is also a podman-ism
#   --restart           /restart_bot now exits cleanly and relies on this
#   key via env var     the key never enters the image and needs no mount
set -eu

cd "$(dirname "$0")"

if [ ! -f .env ]; then
    echo "error: .env is missing (copy .env.example and fill it in)" >&2
    exit 1
fi
if [ ! -f service-account.json ]; then
    echo "error: service-account.json is missing" >&2
    echo "       download the key from Google Cloud Console and save it here" >&2
    exit 1
fi

docker build -t registration_bot .

# data/ is a named volume, not a bind mount. Under rootless Docker the host
# user maps to container uid 0, so a host-owned bind mount is unwritable by the
# image's unprivileged "bot" user -- and the failure surfaces late, as a
# PermissionError while saving the texts mirror. A named volume is owned by the
# container user, so it works under both rootless and conventional daemons.
#
# To inspect it:
#   docker run --rm -v registration_bot_data:/d alpine ls -la /d
#   docker cp registration_bot:/app/data/students.csv .
#
# The key is passed as a base64 env var rather than bind-mounted. Under a
# runtime with uid remapping, a mounted 0600 key shows up owned by a different
# uid inside the container and is unreadable -- which then falls back to the
# cached texts and *looks* like a successful start. This keeps the key file at
# 0600 on disk, out of the image, and readable by the process regardless of uid.
SERVICE_ACCOUNT_JSON_B64="$(base64 -w0 service-account.json)"
export SERVICE_ACCOUNT_JSON_B64

exec docker run \
    --name registration_bot \
    --rm \
    --env-file .env \
    --env SERVICE_ACCOUNT_JSON_B64 \
    --restart unless-stopped \
    --sysctl net.ipv6.conf.all.disable_ipv6=1 \
    -v registration_bot_data:/app/data \
    registration_bot
