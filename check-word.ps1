param([Parameter(Mandatory=$true)][string]$Document, [string]$Render)
$ErrorActionPreference = 'Stop'
$word = New-Object -ComObject Word.Application
try {
    $word.DisplayAlerts = 0
    $word.AutomationSecurity = 3
    $doc = $word.Documents.Open([IO.Path]::GetFullPath($Document), $false, $true)
    try {
        $doc.Repaginate()
        if ($Render) {
            $doc.ExportAsFixedFormat([IO.Path]::GetFullPath($Render), 17)
        }
        $pages = $doc.ComputeStatistics(2)
    } finally {
        try { $doc.Close() } catch [System.Runtime.InteropServices.COMException] { }
    }
} finally {
    try { $word.Quit() } catch [System.Runtime.InteropServices.COMException] { }
}
Write-Output $pages
