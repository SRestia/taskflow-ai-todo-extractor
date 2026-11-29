#!/bin/bash
# macOS: double-click in Finder to stop TaskFlow. The database and installed add-ons are kept.
cd "$(dirname "$0")" || exit 1
export PATH="$PATH:/Applications/Docker.app/Contents/Resources/bin:$HOME/.docker/bin:/usr/local/bin:/opt/homebrew/bin"
echo "[TaskFlow] Stopping..."
if docker compose down; then
    echo "[TaskFlow] Stopped. Your data was kept."
else
    echo "[TaskFlow] Could not stop TaskFlow. Is Docker Desktop running?"
    exit 1
fi
