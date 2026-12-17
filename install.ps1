<#
.SYNOPSIS
    Deploys this customized Simply Love theme fork and companion rotation tools
    to a local ITGmania installation without touching Songs/, Save/, or rotation state.

.EXAMPLE
    .\install.ps1
    .\install.ps1 -ItgRoot "D:\Games\ITGmania"
#>
[CmdletBinding()]
param(
    [string]$ItgRoot = "C:\Games\ITGmania",
    [switch]$SkipTheme,
    [switch]$SkipCompanion
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path

if (-not (Test-Path $ItgRoot)) {
    Write-Error "ITGmania directory not found at '$ItgRoot'. Install official ITGmania (v1.3.0+) first or pass -ItgRoot <path>."
    exit 1
}

$running = Get-Process -Name "ITGmania" -ErrorAction SilentlyContinue
if ($running) {
    Write-Error "ITGmania is currently running. Please close ITGmania before running install.ps1."
    exit 1
}

if (-not $SkipTheme) {
    $themeDest = Join-Path $ItgRoot "Themes\Simply Love"
    Write-Host "[Theme] Replacing '$themeDest' cleanly (per Simply Love upgrade guidelines)..." -ForegroundColor Cyan

    if (Test-Path $themeDest) {
        Remove-Item -Path $themeDest -Recurse -Force
    }
    New-Item -ItemType Directory -Path $themeDest -Force | Out-Null

    $excludeDirs = @(".git", ".github", "companion")
    $excludeFiles = @(".gitignore", ".gitattributes", "install.ps1", "CUSTOM_README.md")

    Get-ChildItem -Path $RepoRoot -Force | ForEach-Object {
        if ($_.PSIsContainer) {
            if ($excludeDirs -notcontains $_.Name) {
                Copy-Item -Path $_.FullName -Destination (Join-Path $themeDest $_.Name) -Recurse -Force
            }
        } else {
            if ($excludeFiles -notcontains $_.Name) {
                Copy-Item -Path $_.FullName -Destination (Join-Path $themeDest $_.Name) -Force
            }
        }
    }
    Write-Host "[Theme] Deployed Simply Love theme successfully." -ForegroundColor Green
}

if (-not $SkipCompanion) {
    $compRoot = Join-Path $RepoRoot "companion"
    $dataDest = Join-Path $ItgRoot "Data"
    New-Item -ItemType Directory -Path $dataDest -Force | Out-Null

    Write-Host "[Companion] Copying Python scripts to '$dataDest'..." -ForegroundColor Cyan
    Get-ChildItem -Path (Join-Path $compRoot "Data") -File | ForEach-Object {
        Copy-Item -Path $_.FullName -Destination (Join-Path $dataDest $_.Name) -Force
    }

    Write-Host "[Companion] Copying launcher scripts to '$ItgRoot'..." -ForegroundColor Cyan
    Get-ChildItem -Path $compRoot -File | ForEach-Object {
        Copy-Item -Path $_.FullName -Destination (Join-Path $ItgRoot $_.Name) -Force
    }
    Write-Host "[Companion] Deployed companion tools successfully (existing Songs/, Save/, and daily_rotation_state.json untouched)." -ForegroundColor Green
}

Write-Host "`nAll done! Launch ITGmania using '$ItgRoot\Launch_ITGmania_Rotation.vbs' or '.bat'." -ForegroundColor Yellow
