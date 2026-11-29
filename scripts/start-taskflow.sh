#!/bin/bash
# Starts TaskFlow on macOS (and Linux): checks Docker, creates the local secrets once, builds and
# starts the stack with retries, waits until it answers, then opens it. The macOS twin of
# scripts/start-taskflow.ps1; run it through Start-TaskFlow.command (double-click in Finder).
# Everything it does is logged to logs/start-taskflow.log; secrets never reach the log or screen.
# Local OCR and the local model are optional add-ons installed from the app, not here.

set -u
root="$(cd "$(dirname "$0")/.." && pwd -P)"
cd "$root" || exit 1
mkdir -p logs
log="$root/logs/start-taskflow.log"
app_url="http://localhost:5173/"
docker_url="https://www.docker.com/products/docker-desktop/"
ports="5173 8000 5432 6379"
# Docker Desktop's command-line tools are not always on PATH when Finder starts a script.
export PATH="$PATH:/Applications/Docker.app/Contents/Resources/bin:$HOME/.docker/bin:/usr/local/bin:/opt/homebrew/bin"

say() { printf '[TaskFlow] %s\n' "$1"; printf '%s %s\n' "$(date '+%Y-%m-%dT%H:%M:%S')" "$1" >> "$log"; }
fail() {
    echo
    say "STOPPED: $1"
    shift
    for hint in "$@"; do say "  - $hint"; done
    say "  - Details are in logs/start-taskflow.log"
    exit 1
}
docker_ready() { docker info >/dev/null 2>&1; }
wait_until() { # wait_until SECONDS COMMAND...
    local deadline=$(( $(date +%s) + $1 )); shift
    while [ "$(date +%s)" -lt "$deadline" ]; do "$@" && return 0; sleep 3; done
    return 1
}
# shellcheck disable=SC2329  # called through wait_until
url_ok() { curl -s -o /dev/null -m 5 -w '%{http_code}' "$1" | grep -q '^[1-4]'; }
open_url() { open "$1" 2>/dev/null || xdg-open "$1" >/dev/null 2>&1 || true; }
# 32 random bytes in URL-safe base64: a valid Fernet key; the same form serves as the Django secret.
new_secret() { openssl rand -base64 "$1" | tr '+/' '-_' | tr -d '\n'; }

open_docker() {
    if [ -d /Applications/Docker.app ] || [ -d "$HOME/Applications/Docker.app" ]; then
        say "Opening Docker Desktop..."
        open -a Docker 2>/dev/null || true
    fi
    say "Waiting for Docker to be ready (up to 5 minutes)..."
    wait_until 300 docker_ready || fail "Docker Desktop did not become ready." \
        "Open Docker Desktop yourself and wait until it shows 'Engine running'." \
        "If it asks you to accept its terms or grant permissions, do that first." \
        "Then run Start-TaskFlow.command again."
}

echo >> "$log"
say "Starting TaskFlow from $root"

# 1. Docker Desktop is installed and running.
if ! command -v docker >/dev/null 2>&1; then
    open_url "$docker_url"
    fail "Docker Desktop is not installed." \
        "Install Docker Desktop from $docker_url (the page has been opened for you)." \
        "Open Docker Desktop once and wait for 'Engine running', then run Start-TaskFlow.command again."
fi
docker_ready || open_docker
docker compose version >/dev/null 2>&1 || fail "Docker Compose v2 is missing." "Update Docker Desktop to the latest version, then try again."
say "Docker is ready."

# 2. Local secrets, created once. The encryption key must never change afterwards:
#    saved API keys and account tokens are sealed with it.
[ -f .env ] || echo "# Local TaskFlow settings. Created by Start-TaskFlow; keep this file private." > .env
created=""
set_secret() { # set_secret NAME BYTES PLACEHOLDER
    local current
    current="$(grep -E "^$1=" .env | tail -n 1 | cut -d= -f2- | tr -d '[:space:]')"
    if [ -n "$current" ] && [ "$current" != "$3" ]; then return; fi
    local value; value="$(new_secret "$2")"
    if grep -qE "^$1=" .env; then
        awk -v name="$1" -v value="$value" 'index($0, name "=") == 1 { print name "=" value; next } { print }' .env > .env.tmp && mv .env.tmp .env
    else
        [ -z "$(tail -c 1 .env)" ] || echo >> .env
        echo "$1=$value" >> .env
    fi
    created="$created $1"
}
set_secret DJANGO_SECRET_KEY 48 "replace-with-a-local-development-secret"
set_secret SOURCE_TOKEN_ENCRYPTION_KEYS 32 ""
chmod 600 .env 2>/dev/null || true
if [ -n "$created" ]; then say "Created local secrets in .env:$created."; else say "Local secrets already exist in .env."; fi

# 3. The ports TaskFlow needs are free. Another copy of TaskFlow (another folder) holds them
#    through Docker itself, so look at containers that are not this folder's.
own="$(docker compose ps -q 2>/dev/null)"
for port in $ports; do
    for id in $(docker ps -q --filter "publish=$port" 2>/dev/null); do
        if ! printf '%s\n' "$own" | grep -q "^$id"; then
            folder="$(docker inspect "$id" --format '{{index .Config.Labels "com.docker.compose.project.working_dir"}}' 2>/dev/null)"
            fail "Another copy of TaskFlow (or another app) is already running${folder:+, from $folder}." \
                "Use that one at $app_url, or stop it (Stop-TaskFlow.command in that folder)." \
                "Then run Start-TaskFlow.command here again."
        fi
    done
done
if [ -z "$(docker compose ps -q --status running 2>/dev/null)" ] && command -v lsof >/dev/null 2>&1; then
    busy=""
    for port in $ports; do
        owner="$(lsof -nP -iTCP:"$port" -sTCP:LISTEN 2>/dev/null | awk 'NR == 2 { print $1 }')"
        case "$owner" in ""|com.docke*|docker*|vpnkit*) ;; *) busy="$busy port $port is used by $owner;" ;; esac
    done
    [ -z "$busy" ] || fail "Another program is using a port TaskFlow needs ($busy)." \
        "Ports 5432 and 6379 are usually a locally installed PostgreSQL or Redis (for example from Homebrew): stop that service." \
        "Then run Start-TaskFlow.command again."
fi

# 4. Build and start, retrying network hiccups. Rebuilding re-exports the large backend image even
#    when nothing changed, so it only happens when the files differ from the last good build.
#    The fingerprint (path, size, modified time) also works for a zip download without git.
built="$root/logs/built-version.txt"
if stat -c '%s' . >/dev/null 2>&1; then stat_format=(-c '%n|%s|%Y'); else stat_format=(-f '%N|%z|%m'); fi  # GNU, else macOS
version="$(find backend frontend -type f \
    -not -path '*/node_modules/*' -not -path '*/dist/*' -not -path '*/__pycache__/*' -not -path '*/media/*' \
    -not -path '*/.pytest_cache/*' -not -path '*/.cache/*' -exec stat "${stat_format[@]}" {} + 2>/dev/null \
    | LC_ALL=C sort | { shasum -a 256 2>/dev/null || sha256sum; } | cut -d' ' -f1)"
if [ "$version" != "$(cat "$built" 2>/dev/null)" ]; then
    compose_args=(up -d --build)
    say "Building and starting TaskFlow. The first build downloads and builds everything (about 5-10 minutes)."
else
    compose_args=(up -d)
    say "Starting TaskFlow (already built for this version)."
fi
started=""
for attempt in 1 2 3; do
    say "Attempt $attempt of 3: docker compose ${compose_args[*]}"
    if docker compose "${compose_args[@]}" 2>&1 | tee -a "$log"; [ "${PIPESTATUS[0]}" -eq 0 ]; then
        started=1; break
    fi
    if [ "$attempt" -lt 3 ]; then
        say "That attempt failed; retrying in 20 seconds (a slow or dropped download is the usual cause)."
        sleep 20
        docker_ready || { say "Docker stopped during the build; reopening it."; open_docker; }
    fi
done
[ -n "$started" ] || fail "TaskFlow could not be built or started after 3 attempts." \
    "Check the internet connection and that Docker Desktop has at least 20 GB of free disk space (Settings > Resources)." \
    "Then run Start-TaskFlow.command again; finished steps are reused, so it continues where it stopped."
echo "$version" > "$built"

# 5. Wait until the backend and the web app answer; restart once if the backend is slow to come up.
say "Waiting for the backend to answer..."
if ! wait_until 240 url_ok "http://127.0.0.1:8000/api/health/"; then
    say "The backend is not answering yet; restarting it once."
    docker compose up -d >> "$log" 2>&1
    if ! wait_until 180 url_ok "http://127.0.0.1:8000/api/health/"; then
        docker compose logs --tail 40 backend >> "$log" 2>&1
        fail "The backend did not start." "The last backend log lines were saved to logs/start-taskflow.log." \
            "Run Start-TaskFlow.command again; if it fails twice, send that log file to the TaskFlow team."
    fi
fi
say "Waiting for the web app..."
if ! wait_until 180 url_ok "$app_url"; then
    docker compose logs --tail 40 frontend >> "$log" 2>&1
    fail "The web app did not start." "Run Start-TaskFlow.command again; if it fails twice, send logs/start-taskflow.log to the TaskFlow team."
fi

# 6. Account connections call back to https://localhost:5174. Once the Manual's certificate
#    (section 2.2) exists, start the HTTPS gateway and open that origin instead of plain HTTP.
cert_file="${TASKFLOW_HTTPS_CERT:-$root/slack-api-spike/certs/localhost.pem}"
https_url="https://localhost:5174/"
if [ -f "$cert_file" ] && command -v node >/dev/null 2>&1; then
    if ! url_ok "$https_url"; then
        mkdir -p "$root/.baseline-results"
        nohup node "$root/scripts/local-https-proxy.mjs" >> "$root/.baseline-results/local-https.stdout.log" 2>> "$root/.baseline-results/local-https.stderr.log" &
    fi
    if wait_until 15 url_ok "$https_url"; then app_url="$https_url"
    else say "The HTTPS gateway did not start (see .baseline-results/local-https.stderr.log); account connections need it."; fi
fi

# 7. Open it.
say "TaskFlow is running: $app_url"
open_url "$app_url"
echo
echo "  Next steps"
echo "    1. Create an account on the page that just opened."
echo "    2. Connections > Switch engine: paste a DeepSeek, OpenAI or Claude API key."
echo "    3. Connect Gmail, Outlook, Slack or Zoom (see the Manual page), or use Import."
echo "  Optional: local OCR and the local model can be installed later under Connections > Switch engine > Local."
echo
echo "  To stop TaskFlow, double-click Stop-TaskFlow.command. Your data is kept."
exit 0
