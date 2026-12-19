param([switch]$Demo, [switch]$Annotation, [switch]$Client)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$projectPython = Join-Path $PSScriptRoot '..\runtime\.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $projectPython)) {
    throw 'Project Python not found. See README.md to create a virtual environment.'
}
if ($Annotation) {
    $archive = Join-Path $PSScriptRoot '..\训练迭代'
    $manifests = @()
    if (Test-Path -LiteralPath $archive) {
        $latest = Get-ChildItem -LiteralPath $archive -Directory |
            Where-Object { $_.Name -match '^第\d+轮' -and (Test-Path -LiteralPath (Join-Path $_.FullName '标注结果')) } |
            Sort-Object -Property @{ Expression = { [int]($_.Name -replace '^第(\d+)轮.*$', '$1') }; Descending = $true } |
            Select-Object -First 1
        if ($latest) {
            $manifests = @(Get-ChildItem -LiteralPath (Join-Path $latest.FullName '标注结果') -File -Filter '训练集*.csv' |
                Sort-Object Name | ForEach-Object { $_.FullName })
        }
    }
    if ($manifests.Count -eq 0) {
        $fallback = Join-Path $PSScriptRoot '..\训练集0\manifest.csv'
        if (Test-Path -LiteralPath $fallback) { $manifests = @($fallback) }
    }
    if ($manifests.Count -gt 0) { & $projectPython app.py --annotation @manifests }
    else { & $projectPython app.py --annotation }
} elseif ($Client) {
    & $projectPython client_app.py
} elseif ($Demo) {
    & $projectPython app.py --demo
} else {
    & $projectPython app.py
}
exit $LASTEXITCODE
