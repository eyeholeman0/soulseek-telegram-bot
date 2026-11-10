#!/usr/bin/env bash
# Deploy the committed code to the VPS by copying files over SSH.
#
# The server keeps NO git checkout and NO git credentials: `git archive`
# builds the payload locally, the remote side wipes the deploy directory
# (keeping only the server's .env), unpacks the payload in its place, then
# rebuilds and restarts the Docker containers.
#
# Usage: scripts/deploy.sh [ssh-host] [remote-dir]
#   ssh-host    SSH alias/host to deploy to   (default: personal-vps)
#   remote-dir  directory the app lives in    (default: /opt/soulseek-telegram-bot)
set -euo pipefail

HOST="${1:-personal-vps}"
REMOTE_DIR="${2:-/opt/soulseek-telegram-bot}"

cd "$(git rev-parse --show-toplevel)"

if ! git diff --quiet || ! git diff --cached --quiet; then
    echo "WARNING: uncommitted local changes exist — deploying HEAD, not the working tree." >&2
fi

payload="$(mktemp -t soulseek-deploy-XXXXXX.tar)"
trap 'rm -f "$payload"' EXIT
echo ">> Packaging commit $(git rev-parse --short HEAD) for $HOST:$REMOTE_DIR"
git archive --format=tar -o "$payload" HEAD

echo ">> Uploading and replacing $REMOTE_DIR"
scp -q "$payload" "$HOST:/tmp/soulseek-deploy.tar"
ssh "$HOST" bash -s "$REMOTE_DIR" <<'REMOTE'
set -euo pipefail
target="$1"
mkdir -p "$target"
# Replace the tree in place (only .env — the server-side secrets — survives):
# this also removes any leftover .git checkout from the old git-based deploy.
find "$target" -mindepth 1 -maxdepth 1 ! -name '.env' -exec rm -rf {} +
tar -xf /tmp/soulseek-deploy.tar -C "$target"
rm -f /tmp/soulseek-deploy.tar
if [ -f "$target/.env" ]; then
    echo "   kept $target/.env"
else
    echo "WARNING: no $target/.env found — the bot will not start without one." >&2
fi
REMOTE

echo ">> Rebuilding and restarting containers"
# sudo: the deploy user on the VPS is not in the docker group (passwordless sudo).
ssh "$HOST" "cd '$REMOTE_DIR' && sudo docker compose up -d --build && sudo docker compose ps"
echo ">> Deployed $(git rev-parse --short HEAD) to $HOST:$REMOTE_DIR"
