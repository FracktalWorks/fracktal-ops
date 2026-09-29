# Open Prisma Studio on the PRODUCTION database, view-only -- from PowerShell.
#
#   .\scripts\prod-db-studio.ps1              # opens Studio in your browser
#   .\scripts\prod-db-studio.ps1 --password   # print the read-only login for Cloud SQL Studio / DBeaver
#
# Runs scripts/prod-db-studio.sh with Git Bash. In PowerShell, plain `bash`
# is usually WSL, which can't see this checkout or use Windows gcloud.
$ErrorActionPreference = 'Stop'

$candidates = @(
  "$env:ProgramFiles\Git\bin\bash.exe",
  "${env:ProgramFiles(x86)}\Git\bin\bash.exe",
  "$env:LOCALAPPDATA\Programs\Git\bin\bash.exe"
)
$git = Get-Command git -ErrorAction SilentlyContinue
if ($git) { $candidates += (Join-Path (Split-Path (Split-Path $git.Source)) 'bin\bash.exe') }
$gitBash = $candidates | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1
if (-not $gitBash) { throw "Git Bash not found. Install Git for Windows, or run scripts/prod-db-studio.sh from a Git Bash window." }

& $gitBash (Join-Path $PSScriptRoot 'prod-db-studio.sh') @args
exit $LASTEXITCODE
