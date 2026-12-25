<#
.SYNOPSIS
    Athena installer for Windows.

.DESCRIPTION
    irm https://github.com/PrometheanForgeStudio/athena/releases/latest/download/install.ps1 | iex

    With options:
    & ([scriptblock]::Create((irm https://github.com/PrometheanForgeStudio/athena/releases/latest/download/install.ps1))) -Version 0.2.0

    What it does:
      1. Detects a container runtime (Docker Engine in WSL2, Podman, Rancher Desktop).
         Athena doesn't install one on Windows; it prints setup steps when none is found.
      2. Installs uv (https://github.com/astral-sh/uv) if missing.
      3. Installs the Athena server from the GitHub release with `uv tool install`.
      4. Registers Athena to start at logon for the current user.
      5. Adds Athena's bin folder (athena.exe) to your user PATH.

.PARAMETER Version
    Install a specific version (default: latest release, or the newest pre-release
    while there is no stable one).
.PARAMETER Wheel
    Install this server wheel (a path or URL) instead of a release. For testing unreleased
    code built with scripts/build-wheel.sh.
.PARAMETER DryRun
    Print what would be done without changing anything.
.PARAMETER Uninstall
    Remove Athena (keeps data unless -Purge is given).
.PARAMETER Purge
    With -Uninstall, also delete Athena's data directory.
.PARAMETER Help
    Show this help.
#>
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSAvoidUsingWriteHost', '', Justification = 'Interactive installer output')]
[Diagnostics.CodeAnalysis.SuppressMessageAttribute('PSReviewUnusedParameter', 'Wheel', Justification = 'Read in Resolve-AthenaVersion and Install-Athena; the rule does not see uses inside functions')]
[CmdletBinding()]
param(
    [string]$Version = '',
    [string]$Wheel = '',
    [switch]$DryRun,
    [switch]$Uninstall,
    [switch]$Purge,
    [switch]$Help
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$Repo = 'PrometheanForgeStudio/athena'
$Port = 80
$InstallRoot = Join-Path $env:LOCALAPPDATA 'Athena\app'
$DataDir = Join-Path $env:LOCALAPPDATA 'Athena\data'
$BinDir = Join-Path $InstallRoot 'bin'

function Write-Step([string]$Message) { Write-Host "==> $Message" -ForegroundColor Cyan }
function Write-Warn([string]$Message) { Write-Host "warning: $Message" -ForegroundColor Yellow }

# Runs a command, or only prints it with -DryRun.
function Invoke-Step([string]$Display, [scriptblock]$Action) {
    if ($DryRun) {
        Write-Host "  [dry-run] $Display"
    }
    else {
        $global:LASTEXITCODE = 0
        & $Action
        if ($global:LASTEXITCODE -ne 0) { throw "Command failed ($global:LASTEXITCODE): $Display" }
    }
}

function Test-Command([string]$Name) { [bool](Get-Command $Name -ErrorAction SilentlyContinue) }

function Assert-Windows {
    $onWindows = [Environment]::OSVersion.Platform -eq 'Win32NT'
    if (-not $onWindows) { throw 'This installer is for Windows. On Linux or macOS use install.sh.' }
    $arch = $env:PROCESSOR_ARCHITECTURE
    if ($arch -notin @('AMD64', 'ARM64')) { throw "Unsupported architecture: $arch (AMD64 and ARM64 are supported)" }
    Write-Step "Platform: windows/$($arch.ToLower()) ($([Environment]::OSVersion.Version))"
}

function Resolve-AthenaVersion {
    if ($Wheel) {
        $name = Split-Path $Wheel -Leaf
        if ($name -notmatch '^athena_server-([^-]+)-.*\.whl$') {
            throw '-Wheel must point to an athena_server-<version>-....whl file'
        }
        $script:Version = $Matches[1]
        if ($Wheel -notmatch '^https?://') {
            if (-not (Test-Path -PathType Leaf $Wheel)) { throw "Wheel not found: $Wheel" }
            # Absolute, because uv runs from another directory.
            $script:Wheel = (Resolve-Path $Wheel).Path
        }
        return
    }
    if ($script:Version) { $script:Version = $script:Version.TrimStart('v'); return }
    Write-Step 'Looking up the latest Athena release'
    $api = if ($env:ATHENA_RELEASES_API) { $env:ATHENA_RELEASES_API } else { "https://api.github.com/repos/$Repo" }
    $headers = @{ 'User-Agent' = 'athena-installer' }
    try {
        $release = Invoke-RestMethod "$api/releases/latest" -Headers $headers
        $script:Version = $release.tag_name.TrimStart('v')
        return
    }
    catch {
        # `releases/latest` skips pre-releases, so while only release candidates exist
        # (v0.1.0-rc.N) it answers 404; then take the newest release of any kind.
        Write-Verbose "releases/latest: $_"
    }
    try {
        # Assigned first: Windows PowerShell 5.1 writes a JSON array to the pipeline as one object.
        $releases = Invoke-RestMethod "$api/releases?per_page=1" -Headers $headers
        $release = @($releases)[0]
        $script:Version = $release.tag_name.TrimStart('v')
    }
    catch {
        throw "No Athena release found yet at https://github.com/$Repo/releases"
    }
    if (-not $script:Version) { throw "No Athena release found yet at https://github.com/$Repo/releases" }
    Write-Step "No stable release yet; using pre-release $script:Version"
}

# Windows: detect only (see docs/design/decisions.md).
function Find-ContainerRuntime {
    $found = @()
    if (Test-Command 'wsl') {
        $null = & wsl.exe -e sh -c 'command -v docker' 2>$null
        if ($LASTEXITCODE -eq 0) { $found += 'Docker Engine in WSL2' }
        # A failed probe (no WSL distro) must not leak out as the script's exit code.
        $global:LASTEXITCODE = 0
    }
    if (Test-Command 'podman') { $found += 'Podman' }
    if (Test-Command 'rdctl') { $found += 'Rancher Desktop' }

    if ($found.Count -gt 0) {
        Write-Step "Container runtime found: $($found -join ', ')"
        return
    }
    Write-Warn 'No container runtime found. Athena works without one, but apps and the app store stay hidden until you install one:'
    Write-Host '    Docker Engine in WSL2:  wsl --install, then install docker-ce inside the distro'
    Write-Host '                            https://docs.docker.com/engine/install/ubuntu/'
    Write-Host '    Podman:                 winget install RedHat.Podman, then: podman machine init; podman machine start'
    Write-Host '    Rancher Desktop:        winget install SUSE.RancherDesktop (choose the dockerd engine)'
}

function Install-Uv {
    $uv = Get-Command uv -ErrorAction SilentlyContinue
    if ($uv) {
        Write-Step "uv found: $(& $uv.Source --version)"
        $script:Uv = $uv.Source
        return
    }
    Write-Step 'Installing uv'
    $script:Uv = Join-Path $BinDir 'uv.exe'
    Invoke-Step "download https://astral.sh/uv/install.ps1 and run it with UV_INSTALL_DIR=$BinDir" {
        New-Item -ItemType Directory -Force -Path $BinDir | Out-Null
        $installer = Join-Path ([IO.Path]::GetTempPath()) 'uv-install.ps1'
        Invoke-WebRequest 'https://astral.sh/uv/install.ps1' -OutFile $installer -UseBasicParsing
        $env:UV_INSTALL_DIR = $BinDir
        $env:UV_NO_MODIFY_PATH = '1'
        & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $installer
        Remove-Item $installer -Force
    }
}

# The user's own PATH entries (HKCU), as stored: without the machine entries.
function Get-UserPath {
    $path = [Environment]::GetEnvironmentVariable('Path', 'User')
    if ($path) { return @($path -split ';' | Where-Object { $_ }) }
    return @()
}

# Puts Athena's bin folder (athena.exe, and uv.exe when the installer added it) on the user PATH.
function Register-AthenaPath {
    $entries = Get-UserPath
    if ($entries -contains $BinDir) {
        Write-Step "$BinDir is already on your PATH"
    }
    else {
        Write-Step "Adding $BinDir to your PATH"
        Invoke-Step "set user PATH += $BinDir" {
            [Environment]::SetEnvironmentVariable('Path', (@($entries) + $BinDir) -join ';', 'User')
        }
    }
    # This window too; new terminals read the user PATH themselves.
    if (-not $DryRun -and (($env:Path -split ';') -notcontains $BinDir)) { $env:Path = "$env:Path;$BinDir" }
}

function Unregister-AthenaPath {
    $entries = Get-UserPath
    if ($entries -notcontains $BinDir) { return }
    Write-Step "Removing $BinDir from your PATH"
    Invoke-Step "set user PATH -= $BinDir" {
        [Environment]::SetEnvironmentVariable('Path', (@($entries | Where-Object { $_ -ne $BinDir })) -join ';', 'User')
    }
}

# Keeps Athena's Python, tools and entry point in Athena-owned directories.
function Use-UvEnvironment {
    $env:UV_TOOL_DIR = Join-Path $InstallRoot 'tools'
    $env:UV_TOOL_BIN_DIR = $BinDir
    $env:UV_PYTHON_INSTALL_DIR = Join-Path $InstallRoot 'python'
}

# The wheel's file name uses the PEP 440 version: the release tag v0.1.0-rc.1 holds
# athena_server-0.1.0rc1-py3-none-any.whl. A final version is unchanged.
function Get-WheelVersion([string]$Tag) {
    return $Tag -replace '(\d)[-.]?(a|b|rc)\.?(\d+)$', '$1$2$3'
}

# Downloads the release wheel and SHA256SUMS into $Dir and verifies the wheel. Returns the wheel path.
function Get-VerifiedReleaseWheel([string]$Dir) {
    $base = "https://github.com/$Repo/releases/download/v$Version"
    $name = "athena_server-$(Get-WheelVersion $Version)-py3-none-any.whl"
    $wheelPath = Join-Path $Dir $name
    $sumsPath = Join-Path $Dir 'SHA256SUMS'
    Write-Step "Downloading Athena $Version and its checksums"
    Invoke-WebRequest "$base/$name" -OutFile $wheelPath -UseBasicParsing
    try { Invoke-WebRequest "$base/SHA256SUMS" -OutFile $sumsPath -UseBasicParsing }
    catch { throw "Could not download $base/SHA256SUMS; refusing to install an unverified wheel" }
    Confirm-Checksum $wheelPath $sumsPath
    return $wheelPath
}

# Checks a file against its entry in a SHA256SUMS file; throws on a missing entry or a mismatch.
function Confirm-Checksum([string]$File, [string]$Sums) {
    $name = Split-Path $File -Leaf
    $expected = $null
    foreach ($line in Get-Content $Sums) {
        if ($line -match '^([0-9a-fA-F]{64})\s+\*?(.+?)\s*$' -and $Matches[2] -eq $name) { $expected = $Matches[1]; break }
    }
    if (-not $expected) { throw "SHA256SUMS has no entry for $name; refusing to install" }
    $actual = (Get-FileHash -Algorithm SHA256 -Path $File).Hash
    if ($actual -ne $expected) {
        throw "Checksum mismatch for $name (expected $expected, got $actual); refusing to install"
    }
    Write-Step "Checksum OK: $name"
}

function Install-Athena {
    $athena = Join-Path $BinDir 'athena.exe'
    Write-Step "Installing Athena $Version"
    Use-UvEnvironment
    Invoke-Step "mkdir $BinDir, $DataDir" {
        New-Item -ItemType Directory -Force -Path $BinDir, $DataDir | Out-Null
    }
    $tmp = $null
    try {
        # A release wheel is downloaded and checked against the release's SHA256SUMS first.
        # A -Wheel path or URL is the caller's own build and is installed as given.
        if ($Wheel) {
            $source = $Wheel
            if ($source -match '^https?://') { $source = "athena-server @ $source" }
        }
        elseif ($DryRun) {
            Write-Host "  [dry-run] download and verify athena_server-$(Get-WheelVersion $Version)-py3-none-any.whl against SHA256SUMS"
            $source = "athena_server-$(Get-WheelVersion $Version)-py3-none-any.whl"
        }
        else {
            $tmp = Join-Path ([IO.Path]::GetTempPath()) "athena-install-$([guid]::NewGuid().ToString('N'))"
            New-Item -ItemType Directory -Force -Path $tmp | Out-Null
            $source = Get-VerifiedReleaseWheel $tmp
        }
        Invoke-Step "uv tool install --force --python 3.13 `"$source`"" {
            & $script:Uv tool install --force --python 3.13 $source
        }
    }
    finally {
        if ($tmp) { Remove-Item -Recurse -Force $tmp -ErrorAction SilentlyContinue }
    }
    Write-Step 'Registering Athena to start at logon'
    Invoke-Step "athena service install --data-dir `"$DataDir`"" {
        & $athena service install --data-dir $DataDir
    }
}

function Uninstall-Athena([bool]$PurgeData) {
    Write-Step 'Uninstalling Athena'
    Use-UvEnvironment
    $athena = Join-Path $BinDir 'athena.exe'
    if ($DryRun -or (Test-Path $athena)) {
        Invoke-Step 'athena service uninstall' { & $athena service uninstall }
    }
    $uv = Get-Command uv -ErrorAction SilentlyContinue
    $uvPath = if ($uv) { $uv.Source } else { Join-Path $BinDir 'uv.exe' }
    if ($DryRun -or (Test-Path $uvPath)) {
        Invoke-Step 'uv tool uninstall athena-server' { & $uvPath tool uninstall athena-server }
    }
    Invoke-Step "remove $InstallRoot" { Remove-Item -Recurse -Force $InstallRoot -ErrorAction SilentlyContinue }
    Unregister-AthenaPath
    if ($PurgeData) {
        Write-Step "Deleting data in $DataDir"
        Invoke-Step "remove $DataDir" { Remove-Item -Recurse -Force $DataDir -ErrorAction SilentlyContinue }
    }
    else {
        Write-Step "Kept your data in $DataDir (use -Uninstall -Purge to delete it)"
    }
    Write-Step 'Athena was removed.'
}

if ($Help) {
    if ($PSCommandPath) { Get-Help $PSCommandPath -Detailed }
    else { Write-Host 'Options: -Version <x.y.z>  -Wheel <path|url>  -DryRun  -Uninstall  -Purge  -Help' }
    return
}

Assert-Windows
if ($DryRun) { Write-Step 'Dry run: nothing will be changed' }

if ($Uninstall) {
    Uninstall-Athena -PurgeData $Purge.IsPresent
    return
}

Resolve-AthenaVersion
Find-ContainerRuntime
Install-Uv
Install-Athena
Register-AthenaPath

$ip = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
    Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' } |
    Select-Object -First 1).IPAddress
if (-not $ip) { $ip = 'localhost' }
if ($DryRun) {
    Write-Step "Dry run finished. Athena $Version would be served at http://${ip}:$Port"
    return
}
Write-Step "Athena $Version is installed."
Write-Host ""
Write-Host "  Open: http://${ip}:$Port"
Write-Host ""
