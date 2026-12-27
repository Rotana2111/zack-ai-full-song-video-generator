# Build Windows Standalone EXE + Bundled FFmpeg + Clean Installation Package
$ErrorActionPreference = "Stop"
$ProgressPreference = "SilentlyContinue"

$Root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $Root

$PyInstaller = Join-Path $Root ".venv\Scripts\pyinstaller.exe"
if (-not (Test-Path $PyInstaller)) {
    throw "PyInstaller not found at $PyInstaller. Activate or install .venv dependencies first."
}

Write-Host "=== 1. Building Windows standalone EXE with PyInstaller ===" -ForegroundColor Cyan
& $PyInstaller --noconfirm --clean "zack_video_gen.spec"
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller build failed with exit code $LASTEXITCODE"
}

$DistApp = Join-Path $Root "dist\ZackAIFullSongVideoGenerator"
if (-not (Test-Path (Join-Path $DistApp "ZackAIFullSongVideoGenerator.exe"))) {
    throw "Standalone EXE was not produced at $DistApp"
}

Write-Host "=== 2. Bundling FFmpeg & FFprobe runtime dependencies ===" -ForegroundColor Cyan
$FfmpegOutDir = Join-Path $DistApp "ffmpeg"
New-Item -ItemType Directory -Force -Path $FfmpegOutDir | Out-Null

$FfmpegBin = (Get-Command ffmpeg.exe -ErrorAction SilentlyContinue).Source
$FfprobeBin = (Get-Command ffprobe.exe -ErrorAction SilentlyContinue).Source

if ($FfmpegBin -and (Test-Path $FfmpegBin)) {
    Copy-Item -Path $FfmpegBin -Destination (Join-Path $FfmpegOutDir "ffmpeg.exe") -Force
    Write-Host "Bundled ffmpeg.exe from $FfmpegBin" -ForegroundColor Green
} else {
    Write-Warning "ffmpeg.exe not found on PATH; users will need FFmpeg installed separately."
}

if ($FfprobeBin -and (Test-Path $FfprobeBin)) {
    Copy-Item -Path $FfprobeBin -Destination (Join-Path $FfmpegOutDir "ffprobe.exe") -Force
    Write-Host "Bundled ffprobe.exe from $FfprobeBin" -ForegroundColor Green
}

Write-Host "=== 3. Copying Documentation & Installer Scripts ===" -ForegroundColor Cyan
foreach ($doc in @("README.md", "USER_GUIDE.md", "LICENSE", ".env.example")) {
    $srcDoc = Join-Path $Root $doc
    if (Test-Path $srcDoc) {
        Copy-Item -Path $srcDoc -Destination $DistApp -Force
    }
}

$ReleaseDir = Join-Path $Root "release"
$StagingDir = Join-Path $ReleaseDir "ZackAIFullSongVideoGenerator_v1.0.0_Package"
if (Test-Path $StagingDir) { Remove-Item -Recurse -Force $StagingDir }
New-Item -ItemType Directory -Force -Path $StagingDir | Out-Null

Copy-Item -Path $DistApp -Destination (Join-Path $StagingDir "App") -Recurse -Force
Copy-Item -Path (Join-Path $Root "installer\Install-ZackVideoGenerator.ps1") -Destination $StagingDir -Force
Copy-Item -Path (Join-Path $Root "installer\Install.bat") -Destination $StagingDir -Force
Copy-Item -Path (Join-Path $Root "README.md") -Destination $StagingDir -Force
Copy-Item -Path (Join-Path $Root "USER_GUIDE.md") -Destination $StagingDir -Force

$ZipPath = Join-Path $ReleaseDir "ZackAIFullSongVideoGenerator_v1.0.0_Windows_Installer_Package.zip"
if (Test-Path $ZipPath) { Remove-Item -Force $ZipPath }

Write-Host "=== 4. Creating Clean Installation Package ZIP ===" -ForegroundColor Cyan
Add-Type -AssemblyName System.IO.Compression.FileSystem
[System.IO.Compression.ZipFile]::CreateFromDirectory($StagingDir, $ZipPath, [System.IO.Compression.CompressionLevel]::Optimal, $false)

# Optional Inno Setup compilation if ISCC is installed
$Iscc = Get-Command iscc.exe -ErrorAction SilentlyContinue
if ($Iscc) {
    Write-Host "=== 5. Compiling Inno Setup Native Windows Installer (.exe) ===" -ForegroundColor Cyan
    & $Iscc.Source (Join-Path $Root "installer\zack_video_gen.iss")
}

Write-Host ""
Write-Host "BUILD COMPLETE!" -ForegroundColor Green
Write-Host "Standalone EXE: $DistApp\ZackAIFullSongVideoGenerator.exe"
Write-Host "Install Package: $ZipPath"
