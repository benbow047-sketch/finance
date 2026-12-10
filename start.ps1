$ErrorActionPreference = 'Stop'
try {
    $python = Join-Path $PSScriptRoot 'runtime\python.exe'
    if (-not (Test-Path -LiteralPath $python)) {
        throw '缺少运行文件。请先完整解压 ZIP 压缩包，再打开工具。'
    }
    if (-not (Test-Path -LiteralPath (Join-Path $PSScriptRoot 'ocr-deps\pypdfium2_raw\pdfium.dll'))) {
        throw '找不到安装包自带的 PDF 渲染组件。请重新完整解压 ZIP 压缩包。'
    }
    $env:PYTHONPATH = Join-Path $PSScriptRoot 'ocr-deps'
    $env:PYTHONDONTWRITEBYTECODE = '1'
    & $python (Join-Path $PSScriptRoot 'app.py')
    if ($LASTEXITCODE -ne 0) {
        throw '工具运行中断。请查看上方的错误信息。'
    }
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    [void](Read-Host '按 Enter 关闭窗口')
    exit 1
}
