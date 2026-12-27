# Clean Self-Contained Windows Installer for ZACK AI FULL SONG VIDEO GENERATOR
param(
    [string]$InstallDir = "$env:LOCALAPPDATA\Programs\ZackAIFullSongVideoGenerator",
    [switch]$Uninstall
)

$ErrorActionPreference = "Stop"
$AppName = "ZACK AI FULL SONG VIDEO GENERATOR"
$ExeName = "ZackAIFullSongVideoGenerator.exe"
$StartMenuDir = Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs\$AppName"
$DesktopShortcut = Join-Path ([Environment]::GetFolderPath("Desktop")) "$AppName.lnk"

if ($Uninstall) {
    Write-Host "Uninstalling $AppName..." -ForegroundColor Yellow
    if (Test-Path $InstallDir) { Remove-Item -Recurse -Force $InstallDir }
    if (Test-Path $StartMenuDir) { Remove-Item -Recurse -Force $StartMenuDir }
    if (Test-Path $DesktopShortcut) { Remove-Item -Force $DesktopShortcut }
    Write-Host "Uninstall complete." -ForegroundColor Green
    exit 0
}

$PkgRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$SourceApp = Join-Path $PkgRoot "App"
if (-not (Test-Path (Join-Path $SourceApp $ExeName))) {
    throw "Application payload not found at $SourceApp"
}

Write-Host "Installing $AppName to $InstallDir ..." -ForegroundColor Cyan
if (Test-Path $InstallDir) { Remove-Item -Recurse -Force $InstallDir }
New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
Copy-Item -Path (Join-Path $SourceApp "*") -Destination $InstallDir -Recurse -Force

# Create Start Menu and Desktop shortcuts
$WshShell = New-Object -ComObject WScript.Shell
New-Item -ItemType Directory -Force -Path $StartMenuDir | Out-Null

$ExePath = Join-Path $InstallDir $ExeName
foreach ($lnkPath in @((Join-Path $StartMenuDir "$AppName.lnk"), $DesktopShortcut)) {
    $sc = $WshShell.CreateShortcut($lnkPath)
    $sc.TargetPath = $ExePath
    $sc.WorkingDirectory = $InstallDir
    $sc.Description = "Automated Full-Song AI Music Video Generator"
    $sc.Save()
}

# Add an easy Uninstall helper script inside InstallDir
$UninstallBat = @"
@echo off
powershell -ExecutionPolicy Bypass -Command "Remove-Item -Recurse -Force '$InstallDir'; Remove-Item -Recurse -Force '$StartMenuDir'; Remove-Item -Force '$DesktopShortcut' -ErrorAction SilentlyContinue; Write-Host 'Uninstalled successfully.'"
pause
"@
Set-Content -Path (Join-Path $InstallDir "Uninstall.bat") -Value $UninstallBat -Encoding ASCII

Write-Host ""
Write-Host "Installation complete!" -ForegroundColor Green
Write-Host "Shortcuts created on your Desktop and Start Menu."
Write-Host "Executable: $ExePath"
