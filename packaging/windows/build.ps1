<#
.SYNOPSIS
    Build and locally verify the standalone Windows release artifacts for Smart Committer.
#>
[CmdletBinding()]
param()

$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
Set-Location $RepoRoot

$InitFile = Join-Path $RepoRoot "src\smart_committer\__init__.py"
$VersionMatch = Select-String -Path $InitFile -Pattern '__version__\s*=\s*"([^"]+)"'
if (-not $VersionMatch) {
    throw "Could not determine __version__ from $InitFile"
}
$Version = $VersionMatch.Matches[0].Groups[1].Value
Write-Host "Building Smart Committer v$Version Windows artifacts..." -ForegroundColor Cyan

# 1. Build standalone executable using smart-committer.spec
$VenvPyInstaller = Join-Path $RepoRoot ".venv\Scripts\pyinstaller.exe"
if (Test-Path $VenvPyInstaller) {
    & $VenvPyInstaller --clean --noconfirm smart-committer.spec
}
else {
    uv run --no-sync pyinstaller --clean --noconfirm smart-committer.spec
}
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller build failed with exit code $LASTEXITCODE"
}

$ExePath = Join-Path $RepoRoot "dist\smart-committer.exe"
if (-not (Test-Path $ExePath)) {
    throw "Expected binary not found at $ExePath"
}

# Create lightweight smc.cmd alias shim alongside smart-committer.exe
$SmcCmdPath = Join-Path $RepoRoot "dist\smc.cmd"
"@echo off`r`n`"%~dp0smart-committer.exe`" %*`r`n" | Set-Content -Path $SmcCmdPath -Encoding Ascii -NoNewline

# 2. Smoke-test compiled binary and microservice endpoint
Write-Host "Verifying compiled smart-committer.exe..." -ForegroundColor Cyan
& $ExePath --version
if ($LASTEXITCODE -ne 0) {
    throw "smart-committer.exe --version failed with exit code $LASTEXITCODE"
}
& $ExePath --help | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "smart-committer.exe --help failed with exit code $LASTEXITCODE"
}
& $SmcCmdPath --version | Out-Null
if ($LASTEXITCODE -ne 0) {
    throw "smc.cmd --version failed with exit code $LASTEXITCODE"
}

$proc = Start-Process -FilePath $ExePath -ArgumentList "serve --host 127.0.0.1 --port 18766" -PassThru -WindowStyle Hidden
Start-Sleep -Seconds 3
try {
    $resp = Invoke-WebRequest -Uri "http://127.0.0.1:18766/api/v1/health" -UseBasicParsing -TimeoutSec 5
    if ($resp.StatusCode -ne 200) {
        throw "Unexpected /api/v1/health status code: $($resp.StatusCode)"
    }
    Write-Host "Microservice /api/v1/health OK:" $resp.Content
}
finally {
    if ($proc -and -not $proc.HasExited) {
        Stop-Process -Id $proc.Id -Force
    }
}

# 3. Create portable zip archive (for Scoop and Chocolatey)
$ZipPath = Join-Path $RepoRoot "dist\smart-committer-v$Version-windows-x64.zip"
if (Test-Path $ZipPath) {
    Remove-Item $ZipPath -Force
}
Compress-Archive -Path $ExePath, $SmcCmdPath -DestinationPath $ZipPath

# 4. Build Inno Setup installer (for direct download and Winget)
$Iscc = Get-Command iscc -ErrorAction SilentlyContinue
if (-not $Iscc) {
    $DefaultIscc = Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"
    if (Test-Path $DefaultIscc) {
        $Iscc = $DefaultIscc
    }
    elseif (Test-Path "C:\Program Files (x86)\Inno Setup 6\ISCC.exe") {
        $Iscc = "C:\Program Files (x86)\Inno Setup 6\ISCC.exe"
    }
}
else {
    $Iscc = $Iscc.Source
}

if (-not $Iscc) {
    throw "Inno Setup compiler (ISCC.exe) not found."
}

$IssPath = Join-Path $RepoRoot "packaging\windows\smart-committer.iss"
& $Iscc $IssPath
if ($LASTEXITCODE -ne 0) {
    throw "Inno Setup build failed with exit code $LASTEXITCODE"
}

$SetupPath = Join-Path $RepoRoot "dist\SmartCommitter-Setup-v$Version.exe"

Write-Host "`nBuild & verification complete!" -ForegroundColor Green
Get-FileHash $ExePath, $ZipPath, $SetupPath -Algorithm SHA256 | Format-Table -AutoSize
