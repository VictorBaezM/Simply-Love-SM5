<#
.SYNOPSIS
    Deploys this customized Simply Love theme fork, companion scripts, and
    native ITGmaniaLauncher.exe to a local ITGmania installation without
    touching Songs/, Save/, Program/ITGmania.exe, or rotation state.

.EXAMPLE
    .\install.ps1
    .\install.ps1 -ItgRoot "D:\Games\ITGmania"
#>
[CmdletBinding()]
param(
    [string]$ItgRoot = "C:\Games\ITGmania",
    [switch]$SkipTheme,
    [switch]$SkipCompanion,
    [switch]$SkipLauncher
)

$ErrorActionPreference = "Stop"
$RepoRoot = Split-Path -Parent $MyInvocation.MyCommand.Path

if (-not (Test-Path $ItgRoot)) {
    Write-Error "ITGmania directory not found at '$ItgRoot'. Install official ITGmania (v1.3.0+) first or pass -ItgRoot <path>."
    exit 1
}

$running = Get-Process -Name "ITGmania","ITGmaniaLauncher" -ErrorAction SilentlyContinue
if ($running) {
    Write-Error "ITGmania or ITGmaniaLauncher is currently running. Please close them before running install.ps1."
    exit 1
}

if (-not $SkipTheme) {
    $themeDest = Join-Path $ItgRoot "Themes\Simply Love"
    Write-Host "[Theme] Replacing '$themeDest' cleanly (per Simply Love upgrade guidelines)..." -ForegroundColor Cyan

    if (Test-Path $themeDest) {
        Remove-Item -Path $themeDest -Recurse -Force
    }
    New-Item -ItemType Directory -Path $themeDest -Force | Out-Null

    $excludeDirs = @(".git", ".github", "companion", "launcher")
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

    # Remove legacy .vbs/.bat launchers superseded by ITGmaniaLauncher.exe
    foreach ($legacy in @("Launch_ITGmania_Rotation.bat", "Launch_ITGmania_Rotation.vbs", "Launch_Rotation_Manager.bat", "Launch_Rotation_Manager.vbs")) {
        $legacyPath = Join-Path $ItgRoot $legacy
        if (Test-Path $legacyPath) {
            Remove-Item -Path $legacyPath -Force
            Write-Host "[Cleanup] Removed legacy launcher: $legacy" -ForegroundColor DarkGray
        }
    }

    # Seed fork_update_state.json with the deployed commit SHA so the launcher knows the exact installed revision
    $headSha = ""
    $headFile = Join-Path $RepoRoot ".git\HEAD"
    if (Test-Path $headFile) {
        $headTxt = (Get-Content $headFile -Raw).Trim()
        if ($headTxt -match "^ref:\s+(.+)$") {
            $refPath = Join-Path $RepoRoot (".git\" + ($Matches[1] -replace "/", "\"))
            if (Test-Path $refPath) { $headSha = (Get-Content $refPath -Raw).Trim() }
        } elseif ($headTxt -match "^[0-9a-fA-F]{40}$") {
            $headSha = $headTxt
        }
    }
    if ($headSha) {
        $statePath = Join-Path $dataDest "fork_update_state.json"
        $stateObj = @{
            auto_update = $true
            installed_sha = $headSha
            etag = ""
            last_checked = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
            last_updated = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
        }
        if (Test-Path $statePath) {
            try {
                $existing = Get-Content $statePath -Raw | ConvertFrom-Json
                if ($null -ne $existing.auto_update) { $stateObj.auto_update = [bool]$existing.auto_update }
                if ($existing.last_itgmania_check_date) { $stateObj.last_itgmania_check_date = $existing.last_itgmania_check_date }
                if ($existing.itgmania_latest_version) { $stateObj.itgmania_latest_version = $existing.itgmania_latest_version }
                if ($existing.itgmania_release_url) { $stateObj.itgmania_release_url = $existing.itgmania_release_url }
            } catch {}
        }
        $jsonOut = ($stateObj | ConvertTo-Json -Depth 4) + "`n"
        [System.IO.File]::WriteAllText($statePath, $jsonOut, [System.Text.UTF8Encoding]::new($false))
        Write-Host "[Updater] Recorded deployed commit SHA $($headSha.Substring(0,8)) in fork_update_state.json." -ForegroundColor DarkCyan
    }

    Write-Host "[Companion] Deployed companion tools successfully (existing Songs/, Save/, and daily_rotation_state.json untouched)." -ForegroundColor Green
}

if (-not $SkipLauncher) {
    $csproj = Join-Path $RepoRoot "launcher\ITGmaniaLauncher.csproj"
    $distDir = Join-Path $RepoRoot "launcher\dist"
    if (Test-Path $csproj) {
        Write-Host "[Launcher] Building ITGmaniaLauncher.exe..." -ForegroundColor Cyan
        & dotnet publish $csproj -c Release -r win-x64 --no-self-contained -p:PublishSingleFile=true -p:DebugType=None -p:DebugSymbols=false -o $distDir | Out-Null
        if ($LASTEXITCODE -ne 0) {
            Write-Error "Failed to build ITGmaniaLauncher.exe."
            exit 1
        }
        $builtExe = Join-Path $distDir "ITGmaniaLauncher.exe"
        $destExe = Join-Path $ItgRoot "ITGmaniaLauncher.exe"
        Copy-Item -Path $builtExe -Destination $destExe -Force
        Write-Host "[Launcher] Deployed '$destExe' successfully." -ForegroundColor Green

        # Create clean Desktop shortcut pointing directly to ITGmaniaLauncher.exe and remove old .vbs shortcuts
        try {
            $desktop = [Environment]::GetFolderPath("Desktop")
            foreach ($oldLnk in @("ITGmania (Daily Rotation).lnk", "ITGmania (Rotation Manager).lnk")) {
                $oldPath = Join-Path $desktop $oldLnk
                if (Test-Path $oldPath) {
                    Remove-Item -Path $oldPath -Force
                    Write-Host "[Cleanup] Removed legacy shortcut: $oldLnk" -ForegroundColor DarkGray
                }
            }
            $shell = New-Object -ComObject WScript.Shell
            $lnkPath = Join-Path $desktop "ITGmania Launcher.lnk"
            $sc = $shell.CreateShortcut($lnkPath)
            $sc.TargetPath = $destExe
            $sc.WorkingDirectory = $ItgRoot
            $sc.IconLocation = "$destExe,0"
            $sc.Description = "ITGmania Launcher (Simply Love Custom Fork)"
            $sc.Save()
            Write-Host "[Launcher] Created Desktop shortcut: $lnkPath" -ForegroundColor Green
        } catch {
            Write-Warning "Could not update Desktop shortcut: $_"
        }
    }
}

Write-Host "`nAll done! Launch ITGmania using '$ItgRoot\ITGmaniaLauncher.exe' (or the 'ITGmania Launcher' Desktop shortcut)." -ForegroundColor Yellow
