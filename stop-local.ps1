$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$PidsFile = Join-Path $RootDir "logs\pids.json"

if (-not (Test-Path $PidsFile)) {
    Write-Host "No running local services recorded (logs\pids.json not found)."
    exit 0
}

$entries = Get-Content $PidsFile -Raw | ConvertFrom-Json
foreach ($entry in $entries) {
    $serviceProcess = Get-Process -Id $entry.pid -ErrorAction SilentlyContinue
    if ($serviceProcess) {
        Stop-Process -Id $entry.pid -Force -ErrorAction SilentlyContinue
        Write-Host "Stopped $($entry.name) (PID $($entry.pid))"
    }
}
Remove-Item $PidsFile -Force -ErrorAction SilentlyContinue
