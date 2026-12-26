# Starts the backend and the production frontend. Ctrl+C stops both.
#   powershell -ExecutionPolicy Bypass -File start.ps1
$ErrorActionPreference = "Stop"
$python = Join-Path $PSScriptRoot "..\fe\Scripts\python.exe"
$frontend = Join-Path $PSScriptRoot "frontend"
$next = "node_modules\next\dist\bin\next"

foreach ($port in 8000, 3000) {
    $owner = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($owner) { Write-Host "Port $port is already used by process $($owner.OwningProcess). Stop it first." -ForegroundColor Red; exit 1 }
}

Set-Location $frontend
if (-not (Test-Path "node_modules")) { npm install; if ($LASTEXITCODE) { exit 1 } }
# Build only when a source file is newer than the last build.
$built = Get-Item ".next-prod\BUILD_ID" -ErrorAction SilentlyContinue
$sources = @(Get-ChildItem "src" -Recurse -File) + @(Get-Item "package.json", "next.config.mjs", "tailwind.config.ts")
if (-not $built -or ($sources | Where-Object { $_.LastWriteTime -gt $built.LastWriteTime })) {
    node $next build
    if ($LASTEXITCODE) { exit 1 }
}

$backend = Start-Process $python -ArgumentList "-m", "app.serve" -WorkingDirectory (Join-Path $PSScriptRoot "backend") -NoNewWindow -PassThru
try {
    Write-Host "Open http://localhost:3000" -ForegroundColor Green
    node $next start -p 3000
} finally {
    # Ctrl+C reaches the backend too. Give it time to pause and store a running job.
    $null = $backend.WaitForExit(12000)
    # /T: the venv's python.exe is only a launcher for the real one
    if (-not $backend.HasExited) { taskkill /PID $backend.Id /T /F | Out-Null }
}
