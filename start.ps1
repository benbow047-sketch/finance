$ErrorActionPreference = 'Stop'
try {
    $python = Join-Path $PSScriptRoot 'runtime\python.exe'
    $pdfCommand = Get-Command pdftoppm.exe -ErrorAction SilentlyContinue
    $poppler = if ($pdfCommand) { $pdfCommand.Source } else {
        Get-AppxPackage '*CodexPrimaryRuntime*' | Sort-Object Version -Descending |
            ForEach-Object {
                Join-Path $_.InstallLocation 'dependencies\native\poppler\Library\bin\pdftoppm.exe'
            } | Where-Object { Test-Path -LiteralPath $_ } | Select-Object -First 1
    }
    if (-not $poppler) {
        throw '找不到 PDF 渲染组件。请确认本机已安装 Codex 桌面版。'
    }
    if (-not (Test-Path -LiteralPath $python)) {
        throw '缺少运行文件。请先完整解压 ZIP 压缩包，再打开工具。'
    }
    $env:PYTHONPATH = Join-Path $PSScriptRoot 'ocr-deps'
    $env:PYTHONDONTWRITEBYTECODE = '1'
    & $python (Join-Path $PSScriptRoot 'app.py') $poppler
    if ($LASTEXITCODE -ne 0) {
        throw '工具运行中断。请查看上方的错误信息。'
    }
} catch {
    Write-Host $_.Exception.Message -ForegroundColor Red
    [void](Read-Host '按 Enter 关闭窗口')
    exit 1
}
