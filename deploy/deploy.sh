#!/usr/bin/env bash
# Deploy hansard web service to a target host.
# Usage: ./deploy/deploy.sh [host]  (default: totoro_ts)
set -euo pipefail

HOST="${1:-totoro_ts}"
REPO_DIR="/tank/code/hansard"
VENV_DIR="/tank/cache/venvs/hansard"
SERVICE="hansard"

echo "==> Deploying hansard to $HOST"

/usr/bin/ssh "$HOST" bash <<ENDSSH
set -euo pipefail

echo "--- pulling latest code ---"
cd "$REPO_DIR"
git pull --ff-only origin master

echo "--- setting up venv ---"
if [ ! -d "$VENV_DIR" ]; then
  python3 -m venv "$VENV_DIR"
fi
"$VENV_DIR/bin/pip" install -q --upgrade pip
"$VENV_DIR/bin/pip" install -q fastapi "uvicorn[standard]" jinja2

echo "--- installing service ---"
sudo cp "$REPO_DIR/deploy/hansard.service" /etc/systemd/system/hansard.service
sudo systemctl daemon-reload
sudo systemctl enable hansard
sudo systemctl restart hansard
sudo systemctl status hansard --no-pager -l

echo "--- done ---"
ENDSSH

echo "==> Deployed. Check https://hansard.realmindsai.com.au"
