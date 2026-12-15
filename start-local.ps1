param(
    [switch]$Wait
)

$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$LogsDir = Join-Path $RootDir "logs"
$PidsFile = Join-Path $LogsDir "pids.json"

New-Item -ItemType Directory -Force -Path $LogsDir | Out-Null

$Java17 = "C:\Users\dell\.jdks\ms-17.0.21.0.2\bin\java.exe"
$JavaExe = if (Test-Path $Java17) { $Java17 } else { "java" }

# Stop previously started local services if running
if (Test-Path $PidsFile) {
    $oldPids = Get-Content $PidsFile -Raw | ConvertFrom-Json
    foreach ($entry in $oldPids) {
        Stop-Process -Id $entry.pid -Force -ErrorAction SilentlyContinue
    }
    Remove-Item $PidsFile -Force -ErrorAction SilentlyContinue
}

function Start-FintechService {
    param(
        [string]$Name,
        [int]$Port
    )
    $jar = Join-Path $RootDir "$Name\build\libs\$Name-0.1.0-SNAPSHOT.jar"
    if (-not (Test-Path $jar)) {
        throw "JAR not found: $jar. Run gradlew bootJar first."
    }

    $logFile = (Join-Path $LogsDir "$Name.log") -replace "\\", "/"
    $stdoutFile = Join-Path $LogsDir "$Name-stdout.log"
    $stderrFile = Join-Path $LogsDir "$Name-stderr.log"

    $argsList = @(
        "-Xms64m",
        "-Xmx192m",
        "-jar", $jar,
        "--logging.file.name=$logFile",
        "--logging.structured.format.file=ecs"
    )

    $proc = Start-Process -FilePath $JavaExe `
        -ArgumentList $argsList `
        -WorkingDirectory $RootDir `
        -RedirectStandardOutput $stdoutFile `
        -RedirectStandardError $stderrFile `
        -WindowStyle Hidden `
        -PassThru

    Write-Host "Started $Name (PID $($proc.Id), port $Port)"
    return [PSCustomObject]@{ name = $Name; port = $Port; pid = $proc.Id }
}

function Wait-ForHealth {
    param(
        [string]$Name,
        [int]$Port,
        [int]$TimeoutSeconds = 60
    )
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    $url = "http://localhost:$Port/actuator/health"
    while ((Get-Date) -lt $deadline) {
        try {
            $resp = Invoke-RestMethod -Uri $url -TimeoutSec 2
            if ($resp.status -eq "UP") {
                return "UP"
            }
        } catch {
            Start-Sleep -Seconds 2
        }
    }
    return "DOWN"
}

$started = @()

# Start 3 Core Domain Fintech Microservices
$services = @(
    @{ Name = "payment-service"; Port = 8081 },
    @{ Name = "ledger-service"; Port = 8082 },
    @{ Name = "clearing-service"; Port = 8083 }
)

foreach ($svc in $services) {
    $started += Start-FintechService -Name $svc.Name -Port $svc.Port
}

$started | ConvertTo-Json | Set-Content -Path $PidsFile -Encoding UTF8

# Wait for all services to report UP
$results = foreach ($entry in $started) {
    $status = Wait-ForHealth -Name $entry.name -Port $entry.port -TimeoutSeconds 90
    [PSCustomObject]@{
        Service = $entry.name
        Port    = $entry.port
        PID     = $entry.pid
        Health  = $status
    }
}

$results | Format-Table -AutoSize

if ($Wait) {
    Wait-Process -Id ($started | ForEach-Object { $_.pid }) -ErrorAction SilentlyContinue
}
