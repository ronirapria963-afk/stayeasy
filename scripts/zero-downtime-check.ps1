<#
.SYNOPSIS
  Windows PowerShell version of zero-downtime-check.sh: one request every 0.5 s during a deploy.

.DESCRIPTION
  Each tick calls GET <Url>/api/rooms/ (full chain ALB -> nginx -> rooms-service -> DynamoDB)
  and GET <Url>/version.json (which release answered). Non-200 from /api/rooms/ is a failure.
  Writes one line per request plus a summary to docs\evidence\ (or -OutFile).

.EXAMPLE
  powershell -File scripts\zero-downtime-check.ps1 -Url http://stayeasy-prod.us-east-1.elasticbeanstalk.com -Seconds 600
#>
param(
    [Parameter(Mandatory = $true)][string]$Url,
    [int]$Seconds = 600,
    [string]$OutFile = ""
)

$ErrorActionPreference = "Stop"
$Url = $Url.TrimEnd("/")
$repoRoot = Split-Path -Parent $PSScriptRoot
$evidence = Join-Path $repoRoot "docs\evidence"
New-Item -ItemType Directory -Force $evidence | Out-Null
if (-not $OutFile) {
    $OutFile = Join-Path $evidence ("zero-downtime-{0}.log" -f (Get-Date).ToUniversalTime().ToString("yyyyMMddTHHmmssZ"))
}

# Write a line to the console and append it to the log file (UTF-8, no secrets).
function Write-LogLine([string]$line) {
    Write-Output $line
    Add-Content -Path $OutFile -Value $line -Encoding utf8
}

$total = 0; $failures = 0
$versions = @{}
$end = (Get-Date).AddSeconds($Seconds)
Write-LogLine "# Zero-downtime check against $Url for ${Seconds}s (target interval 0.5s), started $((Get-Date).ToUniversalTime().ToString('s'))Z"
Write-LogLine "# time_utc status_api latency_s version"

while ((Get-Date) -lt $end) {
    $sw = [Diagnostics.Stopwatch]::StartNew()
    try {
        # -UseBasicParsing: no IE engine needed; non-2xx responses throw and are caught below.
        $status = (Invoke-WebRequest -Uri "$Url/api/rooms/" -UseBasicParsing -TimeoutSec 5).StatusCode
    } catch {
        # Non-2xx: keep the HTTP status. No response at all (DNS/network): status 0, like curl's 000.
        $status = if ($_.Exception.Response) { [int]$_.Exception.Response.StatusCode } else { 0 }
    }
    $latency = [math]::Round($sw.Elapsed.TotalSeconds, 3)
    try {
        $version = (Invoke-RestMethod -Uri "$Url/version.json" -TimeoutSec 5).version
    } catch { $version = "unknown" }

    $total++
    $versions[$version] = 1 + [int]$versions[$version]
    $marker = ""
    if ($status -ne 200) { $failures++; $marker = " FAIL" }
    Write-LogLine ("{0} {1} {2} {3}{4}" -f (Get-Date).ToUniversalTime().ToString("HH:mm:ss.fff"), $status, $latency, $version, $marker)
    # Sleep only for what is left of the 0.5 s tick, so a tick starts every 0.5 s when requests are fast.
    $remaining = 500 - [int]$sw.Elapsed.TotalMilliseconds
    if ($remaining -gt 0) { Start-Sleep -Milliseconds $remaining }
}

Write-LogLine "# ---- SUMMARY ----"
Write-LogLine "# total requests: $total"
Write-LogLine "# failed requests: $failures"
foreach ($v in $versions.Keys) { Write-LogLine "# served by version ${v}: $($versions[$v])" }
if ($failures -eq 0) { Write-LogLine "# RESULT: ZERO DOWNTIME (0 failed requests)" } else { Write-LogLine "# RESULT: $failures FAILED REQUESTS" }
Write-Output "Log saved to $OutFile"
if ($failures -gt 0) { exit 1 }
