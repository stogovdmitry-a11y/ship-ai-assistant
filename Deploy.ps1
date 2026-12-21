param([switch]$CheckOnly, [string]$GamePath)

$ErrorActionPreference = 'Stop'
$Project = $PSScriptRoot
$SourceRoot = Join-Path $Project 'Source'
$ExpectedId = 'x4_copilot_probe'

function Find-GamePath {
    $steamPaths = @()
    $steam = Get-ItemProperty -LiteralPath 'HKCU:\Software\Valve\Steam' -ErrorAction SilentlyContinue
    if ($steam.SteamPath) { $steamPaths += $steam.SteamPath }
    if (${env:ProgramFiles(x86)}) { $steamPaths += (Join-Path ${env:ProgramFiles(x86)} 'Steam') }
    $libraries = @($steamPaths)
    foreach ($steamPath in $steamPaths) {
        $vdf = Join-Path $steamPath 'steamapps\libraryfolders.vdf'
        if (Test-Path -LiteralPath $vdf -PathType Leaf) {
            foreach ($match in [regex]::Matches((Get-Content -LiteralPath $vdf -Raw), '(?m)^\s*"path"\s+"([^"\r\n]+)"')) {
                $libraries += $match.Groups[1].Value.Replace('\\', '\')
            }
        }
    }
    $candidates = @($libraries | Select-Object -Unique | ForEach-Object {
        $candidate = Join-Path $_ 'steamapps\common\X4 Foundations'
        if (Test-Path -LiteralPath (Join-Path $candidate 'X4.exe') -PathType Leaf) { $candidate }
    })
    if ($candidates.Count -eq 1) { return $candidates[0] }
    if ($candidates.Count -gt 1) {
        Write-Host 'Multiple X4 installations found:'
        $candidates | ForEach-Object { Write-Host $_ }
    }
    return (Read-Host 'Enter the X4 Foundations game folder (the folder containing X4.exe)').Trim('"')
}

function Find-ModContent([string]$Root) {
    $matches = @(Get-ChildItem -LiteralPath $Root -Recurse -File -Filter 'content.xml' | Where-Object {
        [xml]$manifest = Get-Content -LiteralPath $_.FullName -Raw -Encoding UTF8
        $manifest.content.id -eq $ExpectedId
    })
    if ($matches.Count -ne 1) {
        throw "Expected exactly one content.xml with id '$ExpectedId' in $Root; found $($matches.Count)."
    }
    return $matches[0]
}

function Get-Sha256([string]$Path) {
    $stream = [System.IO.File]::OpenRead($Path)
    $sha = [System.Security.Cryptography.SHA256]::Create()
    try { return [System.BitConverter]::ToString($sha.ComputeHash($stream)) }
    finally {
        $sha.Dispose()
        $stream.Dispose()
    }
}

try {
    Write-Host 'X4 Ship AI Assistant - deployment' -ForegroundColor Cyan
    if (-not (Test-Path -LiteralPath $SourceRoot -PathType Container)) {
        throw 'Missing source. Download or clone the full ship-ai-assistant repository.'
    }
    if (-not $CheckOnly -and (Get-Process -Name 'X4' -ErrorAction SilentlyContinue)) {
        throw 'Close X4 Foundations before deploying the mod.'
    }
    if (-not $GamePath) { $GamePath = Find-GamePath }
    if (-not $GamePath -or -not (Test-Path -LiteralPath (Join-Path $GamePath 'X4.exe') -PathType Leaf)) {
        throw 'The selected X4 Foundations directory does not contain X4.exe.'
    }
    $GamePath = (Resolve-Path -LiteralPath $GamePath).Path
    $extensions = Join-Path $GamePath 'extensions'
    $Destination = Join-Path $extensions 'X4-Copilot-Telemetry-Probe'
    $installed = @()
    if (Test-Path -LiteralPath $extensions -PathType Container) {
        foreach ($directory in Get-ChildItem -LiteralPath $extensions -Directory) {
            $manifest = Join-Path $directory.FullName 'content.xml'
            if (Test-Path -LiteralPath $manifest -PathType Leaf) {
                try { [xml]$content = Get-Content -LiteralPath $manifest -Raw -Encoding UTF8 }
                catch { continue }
                if ($content.content.id -eq $ExpectedId) { $installed += $directory.FullName }
            }
        }
    }
    if ($installed.Count -gt 1) { throw 'Multiple copies of the assistant are installed. Keep a single extension with ID x4_copilot_probe.' }
    if ($installed.Count -eq 1) { $Destination = $installed[0] }
    elseif (Test-Path -LiteralPath $Destination) { throw "Destination is occupied by a different extension: $Destination" }
    $manifestFile = Find-ModContent $SourceRoot
    $modRoot = $manifestFile.Directory.FullName
    [xml]$source = Get-Content -LiteralPath $manifestFile.FullName -Raw -Encoding UTF8
    Write-Host "Source:      $modRoot"
    Write-Host "Destination: $Destination"
    Write-Host "Manifest version: $($source.content.version)"

    if ($CheckOnly) {
        Write-Host 'Check only: no files changed.' -ForegroundColor Green
        exit 0
    }

    if ($installed.Count -eq 1) {
        $backupRoot = Join-Path $Project 'Backups'
        $backup = Join-Path $backupRoot (Get-Date -Format 'yyyyMMdd-HHmmss-fff')
        New-Item -ItemType Directory -Path $backupRoot -Force | Out-Null
        Write-Host "Backing up the installed mod to $backup..."
        Copy-Item -LiteralPath $Destination -Destination $backup -Recurse -Force
    } else {
        New-Item -ItemType Directory -Path $Destination -Force | Out-Null
    }

    Write-Host 'Copying updated files...'
    foreach ($item in (Get-ChildItem -LiteralPath $modRoot -Force)) {
        Copy-Item -LiteralPath $item.FullName -Destination $Destination -Recurse -Force
    }
    # Verify the deployed bytes match the source, without deleting unknown files.
    foreach ($file in (Get-ChildItem -LiteralPath $modRoot -Recurse -File -Force)) {
        $relative = $file.FullName.Substring($modRoot.Length).TrimStart('\')
        $target = Join-Path $Destination $relative
        if ((Get-Sha256 $file.FullName) -ne (Get-Sha256 $target)) {
            throw "Verification failed for $relative. Previous files are backed up in $backup."
        }
    }
    Write-Host 'Deployment complete. You can start X4.' -ForegroundColor Green
    exit 0
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    exit 1
}
