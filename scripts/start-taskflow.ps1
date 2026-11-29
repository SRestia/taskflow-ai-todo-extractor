# Starts TaskFlow on this computer: checks Docker, creates the local secrets once,
# builds and starts the stack with retries, waits until it answers, then opens it.
# Run it through Start-TaskFlow.cmd (Windows). Everything it does is logged to
# logs/start-taskflow.log; secrets are never written to the log or the screen.
# Local OCR and the local model are optional add-ons installed from the app, not here.

$ErrorActionPreference = "Continue"  # Native tools write progress to stderr; check exit codes instead.
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
New-Item -ItemType Directory -Force (Join-Path $root "logs") | Out-Null
$logFile = Join-Path $root "logs\start-taskflow.log"
$appUrl = "http://localhost:5173/"
$dockerUrl = "https://www.docker.com/products/docker-desktop/"

function Say([string]$message, [string]$color = "Gray") {
    Write-Host "[TaskFlow] $message" -ForegroundColor $color
    Add-Content -Path $logFile -Value "$(Get-Date -Format s) $message"
}

function Fail([string]$message, [string[]]$hints) {
    Write-Host ""
    Say "STOPPED: $message" "Red"
    foreach ($hint in $hints) { Say "  - $hint" "Yellow" }
    Say "  - Details are in logs\start-taskflow.log" "Yellow"
    exit 1
}

function Test-DockerReady {
    docker info *> $null
    return $LASTEXITCODE -eq 0
}

function Wait-Until([scriptblock]$check, [int]$seconds) {
    $deadline = (Get-Date).AddSeconds($seconds)
    while ((Get-Date) -lt $deadline) {
        if (& $check) { return $true }
        Start-Sleep -Seconds 3
    }
    return $false
}

function Test-Url([string]$url) {
    try {
        $response = Invoke-WebRequest -UseBasicParsing -Uri $url -TimeoutSec 5
        return $response.StatusCode -lt 500
    } catch {
        return $false
    }
}

# Random URL-safe text; a Fernet key is exactly 32 random bytes in URL-safe base64.
function New-Secret([int]$bytes) {
    $buffer = New-Object byte[] $bytes
    [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($buffer)
    return [Convert]::ToBase64String($buffer).Replace("+", "-").Replace("/", "_")
}

Add-Content -Path $logFile -Value ""
Say "Starting TaskFlow from $root" "Cyan"

# 1. Docker Desktop is installed. Newer versions install per user (LocalAppData\Programs), older ones
#    under Program Files; a window opened before the install still has the old PATH, so re-read it.
$desktopCandidates = @(
    (Join-Path $env:LOCALAPPDATA "Programs\DockerDesktop\Docker Desktop.exe"),
    (Join-Path $env:ProgramFiles "Docker\Docker\Docker Desktop.exe")
)
$env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User")
foreach ($bin in @((Join-Path $env:LOCALAPPDATA "Programs\DockerDesktop\resources\bin"), (Join-Path $env:ProgramFiles "Docker\Docker\resources\bin"))) {
    if ((Test-Path (Join-Path $bin "docker.exe")) -and -not (Get-Command docker -ErrorAction SilentlyContinue)) { $env:Path += ";$bin" }
}
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Start-Process $dockerUrl
    Fail "Docker Desktop is not installed." @(
        "Install Docker Desktop from $dockerUrl (the page has been opened for you).",
        "Open Docker Desktop once and wait for 'Engine running', then run Start-TaskFlow.cmd again."
    )
}

# 2. Docker Desktop is running. It is opened through Explorer, as if double-clicked.
function Start-DockerDesktop {
    $desktop = $desktopCandidates | Where-Object { Test-Path $_ } | Select-Object -First 1
    if ($desktop) {
        Say "Opening Docker Desktop..."
        Start-Process -FilePath "$env:WINDIR\explorer.exe" -ArgumentList "`"$desktop`""
    }
    Say "Waiting for Docker to be ready (up to 5 minutes)..."
    if (-not (Wait-Until { Test-DockerReady } 300)) {
        Fail "Docker Desktop did not become ready." @(
            "Open Docker Desktop yourself and wait until it shows 'Engine running'.",
            "If it asks you to accept its terms or update WSL, do that first ('wsl --update' in a terminal).",
            "Then run Start-TaskFlow.cmd again."
        )
    }
}
if (-not (Test-DockerReady)) { Start-DockerDesktop }
docker compose version *> $null
if ($LASTEXITCODE -ne 0) {
    Fail "Docker Compose v2 is missing." @("Update Docker Desktop to the latest version, then try again.")
}
Say "Docker is ready." "Green"

# 3. Local secrets, created once. The encryption key must never change afterwards:
#    saved API keys and account tokens are sealed with it.
$envFile = Join-Path $root ".env"
# @() keeps a one-line file an array; a bare string would make += concatenate text.
$lines = @(if (Test-Path $envFile) { Get-Content $envFile } else { "# Local TaskFlow settings. Created by Start-TaskFlow; keep this file private." })
$created = @()
foreach ($item in @(
    @{ Name = "DJANGO_SECRET_KEY"; Value = (New-Secret 48); Placeholder = "replace-with-a-local-development-secret" },
    @{ Name = "SOURCE_TOKEN_ENCRYPTION_KEYS"; Value = (New-Secret 32); Placeholder = "" }
)) {
    $index = -1
    for ($i = 0; $i -lt $lines.Count; $i++) { if ($lines[$i] -match "^$($item.Name)=") { $index = $i } }
    $current = if ($index -ge 0) { $lines[$index].Substring($item.Name.Length + 1).Trim() } else { "" }
    if ($current -and $current -ne $item.Placeholder) { continue }
    $line = "$($item.Name)=$($item.Value)"
    if ($index -ge 0) { $lines[$index] = $line } else { $lines += $line }
    $created += $item.Name
}
if ($created.Count) {
    [IO.File]::WriteAllLines($envFile, [string[]]$lines, (New-Object Text.UTF8Encoding($false)))
    Say "Created local secrets in .env: $($created -join ', ')."
} else {
    Say "Local secrets already exist in .env."
}

# 4. The ports TaskFlow needs are free, unless TaskFlow itself already holds them.
#    Another copy of TaskFlow (another folder) holds them through Docker itself, so look at containers.
foreach ($port in 5173, 8000, 5432, 6379) {
    foreach ($id in @(docker ps -q --filter "publish=$port" 2>$null)) {
        # JSON avoids quotes in the template, which Windows PowerShell 5.1 strips from native arguments.
        $labels = (docker inspect $id --format '{{json .Config.Labels}}' 2>$null) | ConvertFrom-Json
        $folder = if ($labels) { $labels.'com.docker.compose.project.working_dir' } else { "" }
        if ($folder -and $folder -ne $root) {
            Fail "Another copy of TaskFlow is already running, from $folder." @(
                "Use that one at $appUrl, or stop it with Stop-TaskFlow.cmd in that folder.",
                "Then run Start-TaskFlow.cmd here again."
            )
        }
    }
}
$running = @(docker compose ps --status running -q 2>$null)
if ($running.Count -eq 0) {
    $dockerProcesses = "com.docker.backend", "com.docker.proxy", "wslrelay", "vpnkit", "docker", "dockerd"
    $busy = @()
    foreach ($port in 5173, 8000, 5432, 6379) {
        $owner = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
        if (-not $owner) { continue }
        $process = Get-Process -Id $owner.OwningProcess -ErrorAction SilentlyContinue
        $name = if ($process) { $process.ProcessName } else { "process $($owner.OwningProcess)" }
        if ($dockerProcesses -notcontains $name) { $busy += "port $port is used by $name" }
    }
    if ($busy.Count) {
        Fail "Another program is using a port TaskFlow needs ($($busy -join '; '))." @(
            "Ports 5432 and 6379 are usually a locally installed PostgreSQL or Redis: stop that service, or quit the program.",
            "Then run Start-TaskFlow.cmd again."
        )
    }
}

# 5. Build and start, retrying network hiccups while downloading images and packages.
#    The code is baked into the images, but rebuilding re-exports the large backend image even
#    when nothing changed, so it only happens when the files differ from the last good build.
#    The fingerprint (path, size, modified time) also works for a zip download without git.
$builtFile = Join-Path $root "logs\built-version.txt"
$skip = '\\(node_modules|dist|__pycache__|media|\.pytest_cache|\.cache)\\'
$files = Get-ChildItem -Path (Join-Path $root "backend"), (Join-Path $root "frontend") -Recurse -File -ErrorAction SilentlyContinue |
    Where-Object { $_.FullName -notmatch $skip } |
    ForEach-Object { "$($_.FullName.Substring($root.Length))|$($_.Length)|$($_.LastWriteTimeUtc.Ticks)" } | Sort-Object
$hasher = [Security.Cryptography.SHA256]::Create()
$version = [BitConverter]::ToString($hasher.ComputeHash([Text.Encoding]::UTF8.GetBytes(($files -join "`n")))).Replace("-", "")
$lastBuilt = if (Test-Path $builtFile) { (Get-Content $builtFile -Raw).Trim() } else { "" }
$composeArgs = if ($version -ne $lastBuilt) { @("up", "-d", "--build") } else { @("up", "-d") }
if ($composeArgs -contains "--build") {
    Say "Building and starting TaskFlow. The first build downloads and builds everything (about 5-10 minutes)." "Cyan"
} else {
    Say "Starting TaskFlow (already built for this version)." "Cyan"
}
$started = $false
for ($attempt = 1; $attempt -le 3 -and -not $started; $attempt++) {
    Say "Attempt $attempt of 3: docker compose $($composeArgs -join ' ')"
    docker compose @composeArgs 2>&1 | ForEach-Object { Write-Host "$_"; Add-Content -Path $logFile -Value "$_" }
    if ($LASTEXITCODE -eq 0) {
        $started = $true
    } elseif ($attempt -lt 3) {
        Say "That attempt failed; retrying in 20 seconds (a slow or dropped download is the usual cause)." "Yellow"
        Start-Sleep -Seconds 20
        if (-not (Test-DockerReady)) {
            Say "Docker stopped during the build; reopening it." "Yellow"
            Start-DockerDesktop
        }
    }
}
if ($started) {
    Set-Content -Path $builtFile -Value $version
} else {
    Fail "TaskFlow could not be built or started after 3 attempts." @(
        "Check the internet connection and that Docker Desktop has at least 20 GB of free disk space (Settings > Resources).",
        "Then run Start-TaskFlow.cmd again; finished steps are reused, so it continues where it stopped."
    )
}

# 6. Wait until the backend and the web app answer; restart once if the backend is slow to come up.
Say "Waiting for the backend to answer..."
$healthy = Wait-Until { Test-Url "http://127.0.0.1:8000/api/health/" } 240
if (-not $healthy) {
    Say "The backend is not answering yet; restarting it once." "Yellow"
    docker compose up -d 2>&1 | ForEach-Object { "$_" } | Add-Content -Path $logFile
    $healthy = Wait-Until { Test-Url "http://127.0.0.1:8000/api/health/" } 180
}
if (-not $healthy) {
    docker compose logs --tail 40 backend 2>&1 | ForEach-Object { "$_" } | Add-Content -Path $logFile
    Fail "The backend did not start." @("The last backend log lines were saved to logs\start-taskflow.log.", "Run Start-TaskFlow.cmd again; if it fails twice, send that log file to the TaskFlow team.")
}
Say "Waiting for the web app..."
if (-not (Wait-Until { Test-Url $appUrl } 180)) {
    docker compose logs --tail 40 frontend 2>&1 | ForEach-Object { "$_" } | Add-Content -Path $logFile
    Fail "The web app did not start." @("Run Start-TaskFlow.cmd again; if it fails twice, send logs\start-taskflow.log to the TaskFlow team.")
}

# 7. Account connections call back to https://localhost:5174. Once the Manual's certificate
#    (section 2.2) exists, start the HTTPS gateway and open that origin instead of plain HTTP.
$certFile = if ($env:TASKFLOW_HTTPS_CERT) { $env:TASKFLOW_HTTPS_CERT } else { Join-Path $root "slack-api-spike\certs\localhost.pem" }
$httpsUrl = "https://localhost:5174/"
if ((Test-Path $certFile) -and (Get-Command node -ErrorAction SilentlyContinue)) {
    # Windows PowerShell 5.1 may not offer TLS 1.2 by default; the Node gateway requires it.
    [Net.ServicePointManager]::SecurityProtocol = [Net.ServicePointManager]::SecurityProtocol -bor [Net.SecurityProtocolType]::Tls12
    if (-not (Test-Url $httpsUrl)) {
        try { & (Join-Path $root "scripts\start-local-https.ps1") 2>&1 | ForEach-Object { "$_" } | Add-Content -Path $logFile } catch { Add-Content -Path $logFile -Value "$_" }
    }
    if (Wait-Until { Test-Url $httpsUrl } 15) { $appUrl = $httpsUrl }
    else { Say "The HTTPS gateway did not start (see .baseline-results\local-https.stderr.log); account connections need it." "Yellow" }
}

# 8. Open it.
Say "TaskFlow is running: $appUrl" "Green"
Start-Process $appUrl
Write-Host ""
Write-Host "  Next steps" -ForegroundColor Cyan
Write-Host "    1. Create an account on the page that just opened."
Write-Host "    2. Connections > Switch engine: paste a DeepSeek, OpenAI or Claude API key."
Write-Host "    3. Connect Gmail, Outlook, Slack or Zoom (see the Manual page), or use Import."
Write-Host "  Optional: local OCR and the local model can be installed later under Connections > Switch engine."
Write-Host ""
Write-Host "  To stop TaskFlow, double-click Stop-TaskFlow.cmd. Your data is kept."
exit 0
