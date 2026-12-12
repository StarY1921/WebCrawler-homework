# 一键检查：语法编译 + 静态检查 + 架构契约 + 全量离线测试。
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

Write-Host "[1/4] compileall" -ForegroundColor Cyan
& $python -m compileall -q crawler launcher_gui.py tests
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

if (Test-Path $ruff) {
    Write-Host "[2/4] ruff" -ForegroundColor Cyan
    & $ruff check crawler launcher_gui.py tests
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} else {
    Write-Host "[2/4] 未安装 ruff，跳过静态检查（pip install -r requirements-dev.txt）" -ForegroundColor Yellow
}

Write-Host "[3/4] import-linter" -ForegroundColor Cyan
& $python -c "import importlinter"
if ($LASTEXITCODE -ne 0) {
    Write-Host "未安装 import-linter。请执行：pip install -r requirements-dev.txt" -ForegroundColor Red
    exit 1
}
& $python -c "from importlinter.cli import lint_imports; raise SystemExit(lint_imports(no_cache=True, no_logo=True))"
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "[4/4] unittest" -ForegroundColor Cyan
# 和 CI 一样按包发现测试，让 tests/__init__.py 在主线程回收 Tk 对象。
& $python -m unittest discover -s tests -t .
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "检查全部通过。" -ForegroundColor Green
