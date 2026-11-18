# Fetch wheels from PyPI through the local proxy, then install them offline.
# Usage: powershell -ExecutionPolicy Bypass -File tools\fetch_wheels.ps1 ruff pillow pyinstaller
param(
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Packages
)

$ErrorActionPreference = 'Stop'
$proxy = 'http://127.0.0.1:7897'
$dest = Join-Path $PSScriptRoot '..\.tmp_pip'
New-Item -ItemType Directory -Force -Path $dest | Out-Null

function Get-WheelUrl {
    param([string]$Name)
    $json = Invoke-RestMethod -Uri "https://pypi.org/pypi/$Name/json" -Proxy $proxy -TimeoutSec 30
    $wheels = $json.urls | Where-Object { $_.packagetype -eq 'bdist_wheel' }
    # Preference: cp312 win_amd64 > py3 none win_amd64 > py3 none any
    $order = @('cp312-cp312-win_amd64', 'cp312-abi3-win_amd64', 'py3-none-win_amd64', 'py3-none-any', 'py2.py3-none-any')
    foreach ($tag in $order) {
        $hit = $wheels | Where-Object { $_.filename -like "*-$tag.whl" } | Select-Object -First 1
        if ($hit) { return $hit }
    }
    return $null
}

$files = @()
foreach ($name in $Packages) {
    $hit = Get-WheelUrl -Name $name
    if (-not $hit) { Write-Output "SKIP $name (no compatible wheel)"; continue }
    $path = Join-Path $dest $hit.filename
    if (-not (Test-Path $path)) {
        Write-Output "GET  $($hit.filename)"
        Invoke-WebRequest -Uri $hit.url -Proxy $proxy -TimeoutSec 120 -UseBasicParsing -OutFile $path
    } else {
        Write-Output "HAVE $($hit.filename)"
    }
    $files += $path
}

if ($files.Count -gt 0) {
    & (Join-Path $PSScriptRoot '..\.venv\Scripts\python.exe') -m pip install --no-index --no-deps @files
    if ($LASTEXITCODE -ne 0) { throw "pip install failed ($LASTEXITCODE)" }
}
Write-Output "DONE total=$($files.Count)"
