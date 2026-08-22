<#
.SYNOPSIS
    One-command local dev environment for fracktal-ops.

.DESCRIPTION
    Brings up all locally-runnable services for this monorepo:
      - apps/backend         (FastAPI + Prisma, uv)              -> port 8001
      - apps/slicer-service  (FastAPI CuraEngine wrapper, uv)     -> port 8002
      - apps/dfm             (FastAPI DFM engine, uv, submodule)  -> port 8006
      - apps/frontend        (Vite dev server, npm)               -> port 8080

    Ports/commands are taken from CLAUDE.md's services table, which is the
    source of truth for this repo:
      backend:        uv run uvicorn main:app --reload --port 8001
      slicer-service: uv run uvicorn main:app --port 8002
      dfm:            uv run uvicorn main:app --port 8006   (from inside apps/dfm)
      frontend:       npm run dev

    NOTE on slicer-service: the real CuraEngine binary this service wraps is
    only unpacked/wired up inside its Docker image (see
    apps/slicer-service/Dockerfile) - running it bare via `uv run uvicorn`
    like this script does is dev-only and will be DEGRADED (slicing calls
    that need the actual CuraEngine executable will fail or need a manually
    unpacked bin/ dir). This matches what CLAUDE.md documents; use
    `docker compose up slicer-service` instead if you need real slicing.

    Each service is started as its own background PowerShell job so this
    script returns control to your terminal immediately instead of blocking
    on any one service. Use `Get-Job` / `Receive-Job -Id <id>` / `Stop-Job`
    to inspect or stop them afterwards, or just close the terminal.

.PARAMETER Force
    Skip the interactive "kill it?" prompt for ports that are already in
    use - kill whatever's holding the port automatically and start fresh.
    Without -Force, an occupied port is reported and you're prompted per
    port; declining leaves that port alone and skips starting that service
    (on the assumption it's already running from a previous invocation).

.EXAMPLE
    ./scripts/dev.ps1
.EXAMPLE
    ./scripts/dev.ps1 -Force
#>

[CmdletBinding()]
param(
    [switch]$Force
)

$ErrorActionPreference = 'Stop'

$RepoRoot = Split-Path -Parent $PSScriptRoot

# Force all service temporary files and caches to be created on E: drive workspace instead of C: drive
$GlobalTmpDir = Join-Path $RepoRoot 'tmp'
if (-not (Test-Path $GlobalTmpDir)) { New-Item -ItemType Directory -Path $GlobalTmpDir -Force | Out-Null }
$env:TMPDIR          = $GlobalTmpDir
$env:TEMP            = $GlobalTmpDir
$env:TMP             = $GlobalTmpDir
$env:PIP_CACHE_DIR   = "E:\.cache\pip"
$env:UV_CACHE_DIR    = "E:\.cache\uv"
$env:NPM_CONFIG_CACHE = "E:\.cache\npm"

# ── Service definitions ─────────────────────────────────────────────────────
# HealthPath: path used for the post-start health poll (see bottom of script).
# Command/Args: how each service is actually launched.
$Services = @(
    [pscustomobject]@{
        Name        = 'backend'
        Port        = 8001
        WorkDir     = Join-Path $RepoRoot 'apps/backend'
        Command     = 'uv'
        Args        = @('run', 'uvicorn', 'main:app', '--reload', '--reload-dir', 'app', '--port', '8001')
        HealthPath  = '/'
        RequireFile = $null
    },
    [pscustomobject]@{
        Name        = 'slicer-service'
        Port        = 8002
        WorkDir     = Join-Path $RepoRoot 'apps/slicer-service'
        Command     = 'uv'
        Args        = @('run', 'uvicorn', 'main:app', '--port', '8002')
        HealthPath  = '/health'
        RequireFile = $null
    },
    [pscustomobject]@{
        Name        = 'dfm'
        Port        = 8006
        WorkDir     = Join-Path $RepoRoot 'apps/dfm'
        Command     = 'uv'
        Args        = @('run', 'uvicorn', 'main:app', '--port', '8006')
        HealthPath  = '/health'
        # apps/dfm is a git submodule (FracktalWorks/DFM-Engine) - empty
        # until `git submodule update --init --recursive` has been run.
        RequireFile = Join-Path $RepoRoot 'apps/dfm/main.py'
    },
    [pscustomobject]@{
        Name        = 'frontend'
        Port        = 8080
        WorkDir     = Join-Path $RepoRoot 'apps/frontend'
        Command     = 'npm'
        Args        = @('run', 'dev')
        HealthPath  = '/'
        RequireFile = $null
    }
)

Write-Host "`n=== fracktal-ops local dev environment ===" -ForegroundColor Cyan
Write-Host "Repo root: $RepoRoot`n"

# ── Step 1: port check ──────────────────────────────────────────────────────
function Get-PortOwner {
    param([int]$Port)
    try {
        $conn = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
            Select-Object -First 1
    } catch {
        $conn = $null
    }
    if (-not $conn) { return $null }

    $proc = Get-Process -Id $conn.OwningProcess -ErrorAction SilentlyContinue
    return [pscustomobject]@{
        Pid  = $conn.OwningProcess
        Name = if ($proc) { $proc.ProcessName } else { 'unknown' }
    }
}

# Whether each service should actually be started this run.
$ShouldStart = @{}

foreach ($svc in $Services) {
    if ($svc.RequireFile -and -not (Test-Path $svc.RequireFile)) {
        Write-Host "[$($svc.Name)] SKIP - $($svc.RequireFile) not found (submodule not checked out; run 'git submodule update --init --recursive')" -ForegroundColor Yellow
        $ShouldStart[$svc.Name] = $false
        continue
    }

    $owner = Get-PortOwner -Port $svc.Port
    if (-not $owner) {
        Write-Host "[$($svc.Name)] port $($svc.Port) is free" -ForegroundColor Green
        $ShouldStart[$svc.Name] = $true
        continue
    }

    Write-Host "[$($svc.Name)] port $($svc.Port) is already in use by PID $($owner.Pid) ($($owner.Name))" -ForegroundColor Yellow

    $kill = $false
    if ($Force) {
        $kill = $true
        Write-Host "  -Force given: killing PID $($owner.Pid)" -ForegroundColor Yellow
    } else {
        $answer = Read-Host "  Kill PID $($owner.Pid) ($($owner.Name)) and start $($svc.Name) fresh? [y/N]"
        $kill = $answer -match '^[Yy]'
    }

    if ($kill) {
        try {
            Stop-Process -Id $owner.Pid -Force -ErrorAction Stop
            Start-Sleep -Milliseconds 500
            Write-Host "  killed PID $($owner.Pid)" -ForegroundColor Green
            $ShouldStart[$svc.Name] = $true
        } catch {
            Write-Host "  failed to kill PID $($owner.Pid): $($_.Exception.Message) - skipping $($svc.Name)" -ForegroundColor Red
            $ShouldStart[$svc.Name] = $false
        }
    } else {
        Write-Host "  leaving PID $($owner.Pid) alone - assuming $($svc.Name) is already running, skipping start" -ForegroundColor DarkYellow
        $ShouldStart[$svc.Name] = $false
    }
}

# ── Step 2: start services as background jobs ───────────────────────────────
Write-Host "`n--- starting services ---" -ForegroundColor Cyan

$Jobs = @{}

foreach ($svc in $Services) {
    if (-not $ShouldStart[$svc.Name]) { continue }

    Write-Host "[$($svc.Name)] starting: $($svc.Command) $($svc.Args -join ' ')  (cwd: $($svc.WorkDir))"

    $job = Start-Job -Name "dev-$($svc.Name)" -ScriptBlock {
        param($WorkDir, $Command, $CmdArgs)
        Set-Location $WorkDir
        & $Command @CmdArgs 2>&1
    } -ArgumentList $svc.WorkDir, $svc.Command, $svc.Args

    $Jobs[$svc.Name] = $job
}

if ($Jobs.Count -eq 0) {
    Write-Host "`nNo services were started." -ForegroundColor Yellow
} else {
    Write-Host "`nStarted $($Jobs.Count) background job(s): $($Jobs.Keys -join ', ')"
    Write-Host "Use 'Get-Job' to list them, 'Receive-Job -Name dev-<service>' to see logs, 'Stop-Job -Name dev-<service>' to stop one."
}

# ── Step 3: wait, then poll health endpoints ────────────────────────────────
Write-Host "`n--- waiting for services to come up (10s) ---" -ForegroundColor Cyan
Start-Sleep -Seconds 10

function Test-Health {
    param([string]$Url)
    try {
        $resp = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 5 -ErrorAction Stop
        return $resp.StatusCode -ge 200 -and $resp.StatusCode -lt 400
    } catch {
        # A response with a non-2xx/3xx status still means "something is
        # listening" - treat any HTTP response at all as reachable.
        if ($_.Exception.Response) { return $true }
        return $false
    }
}

$Results = foreach ($svc in $Services) {
    if (-not $ShouldStart[$svc.Name]) {
        [pscustomobject]@{ Service = $svc.Name; Port = $svc.Port; Status = 'skipped' }
        continue
    }

    $url = "http://localhost:$($svc.Port)$($svc.HealthPath)"
    $up = Test-Health -Url $url
    [pscustomobject]@{
        Service = $svc.Name
        Port    = $svc.Port
        Status  = if ($up) { 'up' } else { 'down' }
    }
}

Write-Host "`n=== health matrix ===" -ForegroundColor Cyan
$Results | Format-Table -AutoSize | Out-String | Write-Host

$down = $Results | Where-Object { $_.Status -eq 'down' }
if ($down) {
    Write-Host "Some services aren't responding yet - this is common on first start (uv sync / npm install / uvicorn reload can take longer than 10s). Re-check with:" -ForegroundColor Yellow
    foreach ($d in $down) {
        Write-Host "  Invoke-WebRequest http://localhost:$($d.Port)$(( $Services | Where-Object Name -eq $d.Service).HealthPath)"
    }
    Write-Host "Or inspect job output: Receive-Job -Name dev-<service>"
}

Write-Host "`nDone. This script does not block - your services keep running as background jobs in this PowerShell session." -ForegroundColor Cyan
