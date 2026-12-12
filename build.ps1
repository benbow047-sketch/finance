param(
    [Parameter(Mandatory=$true)][string]$Python,
    [string]$DependencyDirectory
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

$zip = Join-Path $output 'finance-portable-x64.zip'
& $Python (Join-Path $PSScriptRoot 'package.py') --dependencies $DependencyDirectory --output $zip
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$csc = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
$icon = Join-Path $PSScriptRoot 'finance.ico'
$launcher = Join-Path $output 'InvoiceLauncher.exe'
$setup = Join-Path $output 'finance-setup-x64.exe'
& $csc /nologo /target:winexe /platform:x64 /optimize+ /codepage:65001 /r:System.Windows.Forms.dll "/win32icon:$icon" "/out:$launcher" (Join-Path $PSScriptRoot 'InvoiceLauncher.cs')
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
& $csc /nologo /target:winexe /platform:x64 /optimize+ /codepage:65001 /r:System.Windows.Forms.dll /r:System.IO.Compression.dll /r:System.IO.Compression.FileSystem.dll /r:Microsoft.CSharp.dll "/win32icon:$icon" "/out:$setup" "/resource:$zip,InvoiceApp.zip" "/resource:$launcher,InvoiceLauncher.exe" (Join-Path $PSScriptRoot 'InvoiceInstaller.cs')
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
Get-Item -LiteralPath $zip,$setup | Select-Object Name,Length
