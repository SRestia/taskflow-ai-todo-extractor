$ErrorActionPreference = 'Stop'
$taskflowRoot = Split-Path -Parent $PSScriptRoot
$taskflowLogs = Join-Path $taskflowRoot '.baseline-results'
New-Item -ItemType Directory -Path $taskflowLogs -Force | Out-Null
$taskflowNode = (Get-Command node -ErrorAction Stop).Source
$taskflowProxy = Join-Path $PSScriptRoot 'local-https-proxy.mjs'
$taskflowProcess = Start-Process -FilePath $taskflowNode -ArgumentList ('"' + $taskflowProxy + '"') -WorkingDirectory $taskflowRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $taskflowLogs 'local-https.stdout.log') -RedirectStandardError (Join-Path $taskflowLogs 'local-https.stderr.log')
$taskflowProcess.Id | Set-Content (Join-Path $taskflowLogs 'local-https.pid')
Start-Sleep -Seconds 1
if ($taskflowProcess.HasExited) { throw 'Local HTTPS gateway failed to start. Check .baseline-results/local-https.stderr.log.' }
Write-Output ('Local HTTPS gateway started (PID ' + $taskflowProcess.Id + '): https://localhost:5174')
