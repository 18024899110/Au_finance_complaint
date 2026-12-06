[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path
$environmentFile = Join-Path $projectRoot ".env"

if (-not (Test-Path -LiteralPath $environmentFile)) {
    throw "Missing .env. Run infrastructure/scripts/bootstrap_dev.ps1 first."
}

Push-Location $projectRoot
try {
    docker compose --env-file .env config --quiet
    docker compose --env-file .env --profile api config --quiet
}
finally {
    Pop-Location
}
