param(
    [string]$HostName = "steamdeck.local",
    [string]$User = "deck",
    [int]$Port = 22,
    [switch]$SkipBuild
)

$ErrorActionPreference = "Stop"

$Root = Split-Path -Parent $PSScriptRoot
Push-Location $Root

try {
    if ($SkipBuild) {
        python scripts/package.py --skip-build
    } else {
        python scripts/package.py
    }

    if ($LASTEXITCODE -ne 0) {
        throw "Packaging failed."
    }

    $ZipFile = Join-Path $Root "release\DeckSwitch.zip"
    if (-not (Test-Path $ZipFile)) {
        throw "DeckSwitch.zip not found at $ZipFile"
    }

    $Remote = "$User@$HostName"
    Write-Host "[deploy] Kopiere DeckSwitch.zip nach ${Remote}:/tmp/DeckSwitch.zip ..."
    scp -P $Port $ZipFile "${Remote}:/tmp/DeckSwitch.zip"
    if ($LASTEXITCODE -ne 0) {
        throw "SCP failed."
    }

    Write-Host "[deploy] Entpacke Plugin und starte Decky Loader neu ..."
    $RemoteCmd = "set -e; mkdir -p ~/homebrew/plugins; rm -rf ~/homebrew/plugins/DeckSwitch; unzip -q -o /tmp/DeckSwitch.zip -d ~/homebrew/plugins/; rm -f /tmp/DeckSwitch.zip; sudo systemctl restart plugin_loader"
    ssh -p $Port $Remote $RemoteCmd
    if ($LASTEXITCODE -ne 0) {
        throw "Remote install failed."
    }

    Write-Host "[deploy] Fertig! DeckSwitch wurde auf $HostName installiert und Decky neu gestartet."
} finally {
    Pop-Location
}
