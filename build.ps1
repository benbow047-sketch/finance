param(
    [Parameter(Mandatory=$true)][string]$Python,
    [string]$DependencyDirectory,
    [Parameter(Mandatory=$true)][string]$VCRuntimeDirectory
)

$ErrorActionPreference = 'Stop'
$Python = (Resolve-Path -LiteralPath $Python).Path
$output = Join-Path $PSScriptRoot 'dist'
New-Item -ItemType Directory -Path $output -Force | Out-Null
if (-not $DependencyDirectory) {
    $DependencyDirectory = Join-Path $output 'ocr-deps'
    & $Python -m pip install --upgrade --target $DependencyDirectory -r (Join-Path $PSScriptRoot 'requirements.txt')
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}
$DependencyDirectory = (Resolve-Path -LiteralPath $DependencyDirectory).Path

$csc = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
$icon = Join-Path $PSScriptRoot 'finance.ico'
$launcher = Join-Path $output 'InvoiceLauncher.exe'
$zip = Join-Path $output 'finance-web-portable-1.0.0-x64.zip'
$setup = Join-Path $output 'finance-web-setup-1.0.0-x64.exe'
& $csc /nologo /target:winexe /platform:x64 /optimize+ /codepage:65001 /r:System.Windows.Forms.dll "/win32icon:$icon" "/out:$launcher" (Join-Path $PSScriptRoot 'InvoiceLauncher.cs')
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $Python (Join-Path $PSScriptRoot 'package.py') --dependencies $DependencyDirectory --vc-runtime $VCRuntimeDirectory --launcher $launcher --output $zip
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $csc /nologo /target:winexe /platform:x64 /optimize+ /codepage:65001 /r:System.Windows.Forms.dll /r:System.IO.Compression.dll /r:System.IO.Compression.FileSystem.dll /r:Microsoft.CSharp.dll "/win32icon:$icon" "/out:$setup" "/resource:$zip,InvoiceApp.zip" (Join-Path $PSScriptRoot 'InvoiceInstaller.cs')
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Get-Item -LiteralPath $zip,$setup | Select-Object Name,Length
