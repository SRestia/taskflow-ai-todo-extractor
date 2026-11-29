#!/usr/bin/env bash
# Install or update TaskFlow in /opt/taskflow on a host shared with other services.
# Expects /tmp/taskflow-bundle.tar.gz (compose.yml, web/) and /tmp/taskflow-backend.tar.gz (docker save).
# Touches only /opt/taskflow and appends one site block to the host Caddy at $CADDY_DIR.
set -euo pipefail

VERSION="${1:?usage: install.sh VERSION DOMAIN}"
DOMAIN="${2:?usage: install.sh VERSION DOMAIN}"
# Where the host's existing Caddy keeps its Caddyfile and compose project, and its container name.
CADDY_DIR="${CADDY_DIR:-/opt/caddy}"
CADDY_CONTAINER="${CADDY_CONTAINER:-caddy-caddy-1}"
# Optional: one NAME=value environment variable the host Caddyfile needs in order to validate.
CADDY_VALIDATE_ENV="${CADDY_VALIDATE_ENV:-}"
ROOT=/opt/taskflow
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"

echo "== memory before"; free -m | sed -n 2p

sudo mkdir -p "$ROOT/secrets" "$ROOT/web"
sudo chmod 700 "$ROOT/secrets"
# The web container bind-mounts web/dist: empty it in place so the mount keeps pointing at it.
sudo mkdir -p "$ROOT/web/dist"
sudo find "$ROOT/web/dist" -mindepth 1 -delete
sudo tar -xzf /tmp/taskflow-bundle.tar.gz -C "$ROOT"
gunzip -c /tmp/taskflow-backend.tar.gz | sudo docker load

# Secrets are generated on the host once and never leave it.
if ! sudo test -f "$ROOT/secrets/taskflow.env"; then
  PW="$(python3 -c 'import secrets; print(secrets.token_urlsafe(24))')"
  SK="$(python3 -c 'import secrets; print(secrets.token_urlsafe(50))')"
  FK="$(python3 -c 'import base64, os; print(base64.urlsafe_b64encode(os.urandom(32)).decode())')"
  printf 'POSTGRES_PASSWORD=%s\n' "$PW" | sudo tee "$ROOT/secrets/postgres.env" > /dev/null
  printf 'POSTGRES_PASSWORD=%s\nDJANGO_SECRET_KEY=%s\nSOURCE_TOKEN_ENCRYPTION_KEYS=%s\n' "$PW" "$SK" "$FK" | sudo tee "$ROOT/secrets/taskflow.env" > /dev/null
  sudo chmod 600 "$ROOT/secrets/postgres.env" "$ROOT/secrets/taskflow.env"
  echo "secrets generated"
fi
printf 'TASKFLOW_VERSION=%s\nTASKFLOW_DOMAIN=%s\n' "$VERSION" "$DOMAIN" | sudo tee "$ROOT/.env" > /dev/null

cd "$ROOT"
sudo docker compose -p taskflow up -d --wait --wait-timeout 240 --remove-orphans
curl -fsS http://127.0.0.1:8095/api/health/ > /dev/null && echo "local health ok"

# Host Caddy: add the site once. The Caddyfile is a single-file bind mount, so edit it in place.
if ! sudo grep -q "^$DOMAIN {" "$CADDY_DIR/Caddyfile"; then
  sudo cp "$CADDY_DIR/Caddyfile" "$CADDY_DIR/Caddyfile.bak-taskflow-$STAMP"
  printf '\n%s {\n\tencode zstd gzip\n\theader {\n\t\tStrict-Transport-Security "max-age=31536000"\n\t\t-Server\n\t}\n\treverse_proxy 127.0.0.1:8095\n}\n' "$DOMAIN" | sudo tee -a "$CADDY_DIR/Caddyfile" > /dev/null
  # Validate the host file itself: the running container may still mount an older inode of it.
  if ! sudo docker run --rm ${CADDY_VALIDATE_ENV:+-e "$CADDY_VALIDATE_ENV"} -v "$CADDY_DIR/Caddyfile:/etc/caddy/Caddyfile:ro" caddy:2-alpine \
      caddy validate --config /etc/caddy/Caddyfile --adapter caddyfile > /dev/null 2>&1; then
    sudo cat "$CADDY_DIR/Caddyfile.bak-taskflow-$STAMP" | sudo tee "$CADDY_DIR/Caddyfile" > /dev/null
    echo "Caddy rejected the new site; Caddyfile restored, nothing reloaded." >&2
    exit 1
  fi
  # Restart (a few seconds) rather than reload, so the container mounts the current file.
  (cd "$CADDY_DIR" && sudo docker compose restart caddy)
  echo "caddy site added"
fi

echo "== memory after"; free -m | sed -n 2p
sudo docker stats --no-stream --format '{{.Name}} {{.MemUsage}} {{.CPUPerc}}' | grep '^taskflow-'
