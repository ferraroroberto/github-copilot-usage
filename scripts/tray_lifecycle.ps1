# tray_lifecycle.ps1 — detect / stop / start / verify the tray, in one place.
#
# Called by tray.bat through `python -m src.ps_script` (never inline -Command:
# cmd-side `for /f` capture of inline PowerShell output mangles quoting under
# nested non-interactive callers). Also fine to run directly, from the repo root:
#
#   .venv\Scripts\python.exe -m src.ps_script scripts\tray_lifecycle.ps1
#   .venv\Scripts\python.exe -m src.ps_script scripts\tray_lifecycle.ps1 restart
#
# Under AllSigned it runs as a ScriptBlock, so it must not rely on
# $PSCommandPath or $MyInvocation, and it loads its sibling as text.
#
# Safety: every process match is scoped to THIS repo's .venv path (under either
# spelling of the fleet root, see tray_match.ps1) AND the
# `app.tray` module in the command line, and always excludes the current
# process — no unrelated python/pythonw is ever touched.

param([string]$Action = "")

$ErrorActionPreference = "Stop"
$RepoDir = Split-Path -Parent $PSScriptRoot
. ([scriptblock]::Create([IO.File]::ReadAllText((Join-Path $PSScriptRoot "tray_match.ps1"))))
$VenvDir = Join-Path $RepoDir ".venv"
$Pythonw = Join-Path $VenvDir "Scripts\pythonw.exe"

if (-not (Test-Path $Pythonw)) {
    Write-Output "[error] $Pythonw not found - run tray.bat (or scripts\start.bat) to bootstrap first."
    exit 1
}

# Resolve the port by asking src/config.py, the one place that applies the
# COPILOT_USAGE_PORT env / .env override over config.json over the 8377
# default, so the script polls the port the tray actually binds. Only if that
# probe fails does it fall back to config.json / 8377 and say so.
$Port = 8377
$VenvPython = Join-Path $VenvDir "Scripts\python.exe"
$resolved = $null
try {
    Push-Location $RepoDir
    $resolved = & $VenvPython -c "from src import config; print(int(config.load()['port']))" 2>$null
} catch { $resolved = $null } finally { Pop-Location }
if ($resolved -and "$resolved".Trim() -match "^\d+$") {
    $Port = [int]"$resolved".Trim()
} else {
    Write-Output "[warn] could not resolve the port via src.config - falling back to config.json / 8377."
    $ConfigPath = Join-Path $RepoDir "config.json"
    if (Test-Path $ConfigPath) {
        try {
            $cfg = Get-Content $ConfigPath -Raw | ConvertFrom-Json
            if ($cfg.port) { $Port = [int]$cfg.port }
        } catch { }
    }
}
# The loopback bind is HTTPS with a self-signed certificate once remote access is on, plain HTTP otherwise,
# so the probe tries both and trusts any certificate: it only ever talks to 127.0.0.1.
Add-Type -TypeDefinition @"
using System.Net;
public static class LoopbackTrust {
    public static void Enable() { ServicePointManager.ServerCertificateValidationCallback = delegate { return true; }; }
}
"@
[LoopbackTrust]::Enable()
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
$HealthUrls = @("https://127.0.0.1:$Port/health", "http://127.0.0.1:$Port/health")
$HealthUrl = $HealthUrls -join " or "
# A stated guess, not a measurement: time for the OS to drop the listening
# socket after taskkill, before the port-busy check below.
$PortReleaseWaitMs = 500

function Get-TrayProcesses {
    Get-CimInstance Win32_Process | Where-Object {
        $_.ProcessId -ne $PID -and
        $_.CommandLine -and
        (Test-UnderVenv $_.CommandLine $VenvDir) -and
        $_.CommandLine -match "app\.tray"
    }
}

$existing = @(Get-TrayProcesses)

if ($Action -match "^(--)?restart$") {
    foreach ($p in $existing) {
        Write-Output "[restart] stopping tray PID $($p.ProcessId) ..."
        # taskkill via cmd so its output (incl. "already gone" errors after a
        # /T tree kill) never becomes a terminating PowerShell error.
        cmd /c "taskkill /PID $($p.ProcessId) /T /F >nul 2>&1"
    }
    # Reclaim the port from a leftover dev server, scoped to this repo's venv.
    try {
        $owners = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction Stop |
            Select-Object -ExpandProperty OwningProcess -Unique
    } catch { $owners = @() }
    foreach ($ownerPid in $owners) {
        $proc = Get-CimInstance Win32_Process -Filter "ProcessId = $ownerPid" -ErrorAction SilentlyContinue
        if ($proc -and (Test-UnderVenv $proc.CommandLine $VenvDir)) {
            Write-Output "[restart] reclaiming port $Port from PID $ownerPid ..."
            cmd /c "taskkill /PID $ownerPid /T /F >nul 2>&1"
        }
    }
    Start-Sleep -Milliseconds $PortReleaseWaitMs
} elseif ($existing.Count -gt 0) {
    Write-Output "[ok] tray already running - PID $($existing[0].ProcessId) - $HealthUrl"
    exit 0
}

# If the port is still taken at this point it belongs to someone else — say
# so precisely instead of starting a tray whose server thread cannot bind.
try {
    $busy = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction Stop
} catch { $busy = $null }
if ($busy) {
    $ownerPid = ($busy | Select-Object -First 1).OwningProcess
    Write-Output "[error] port $Port is in use by PID $ownerPid (not this app's tray). Stop it or change 'port' in config.json."
    exit 1
}

Start-Process -FilePath $Pythonw -ArgumentList "-m", "app.tray" -WorkingDirectory $RepoDir -WindowStyle Hidden

# Verify: poll /health up to ~10 s so success means "serving", not "spawned".
$deadline = (Get-Date).AddSeconds(10)
while ((Get-Date) -lt $deadline) {
    try {
        foreach ($url in $HealthUrls) {
            try {
                $resp = Invoke-WebRequest -UseBasicParsing -Uri $url -TimeoutSec 2
            } catch { continue }
            $body = ConvertFrom-Json $resp.Content
            Write-Output "[ok] tray running - dashboard at $($url -replace '/health$', '/') (v$($body.version), build $($body.git_sha))"
            exit 0
        }
    } catch { }
    Start-Sleep -Milliseconds 500
}
Write-Output "[error] tray process started but $HealthUrl did not come up within 10s."
exit 1
