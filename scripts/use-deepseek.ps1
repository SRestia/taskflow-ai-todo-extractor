# Configure this checkout to extract tasks with DeepSeek.
# Put your own key file (one line, "sk-...") at the repository root as DeepSeek-api.txt,
# which is gitignored, then run:
#   powershell -ExecutionPolicy Bypass -File scripts/use-deepseek.ps1
# The key is copied into the gitignored .env and is never printed.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$keyFile = Join-Path $root 'DeepSeek-api.txt'
$envFile = Join-Path $root '.env'

if (-not (Test-Path $keyFile)) { throw 'DeepSeek-api.txt was not found at the repository root.' }
$key = (Get-Content $keyFile -Raw).Trim()
if ($key -notmatch '^sk-[A-Za-z0-9]+$') { throw 'DeepSeek-api.txt does not look like a DeepSeek key (expected sk-...).' }

if (-not (Test-Path $envFile)) { Copy-Item (Join-Path $root '.env.example') $envFile }
$settings = [ordered]@{ AI_TEXT_PROVIDER = 'deepseek'; AI_DEEPSEEK_MODEL = 'deepseek-flash'; DEEPSEEK_API_KEY = $key }
$lines = @(Get-Content $envFile | Where-Object { $line = $_; -not ($settings.Keys | Where-Object { $line -match "^$_=" }) })
$lines += $settings.GetEnumerator() | ForEach-Object { "$($_.Key)=$($_.Value)" }
# No BOM: docker compose would otherwise misread the first variable name.
[IO.File]::WriteAllLines($envFile, [string[]]$lines, (New-Object System.Text.UTF8Encoding $false))
Write-Output 'DeepSeek configured in .env. Run: docker compose up -d --build'
