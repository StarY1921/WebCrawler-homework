# 一键检查：语法编译 + 静态检查 + 全量离线测试。
# 用法：powershell -ExecutionPolicy Bypass -File tools\check.ps1

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

$python = Join-Path $root ".venv\Scripts\python.exe"
$ruff = Join-Path $root ".venv\Scripts\ruff.exe"

if (-not (Test-Path $python)) {
    Write-Host "找不到 .venv，请先创建虚拟环境并安装依赖。" -ForegroundColor Red
    exit 1
}

Write-Host "[1/3] compileall" -ForegroundColor Cyan
& $python -m compileall -q crawler launcher_gui.py tests
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

if (Test-Path $ruff) {
    Write-Host "[2/3] ruff" -ForegroundColor Cyan
    & $ruff check crawler launcher_gui.py tests
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} else {
    Write-Host "[2/3] 未安装 ruff，跳过静态检查（pip install -r requirements-dev.txt）" -ForegroundColor Yellow
}

Write-Host "[3/3] unittest" -ForegroundColor Cyan
& $python -m unittest discover -s tests
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "检查全部通过。" -ForegroundColor Green
