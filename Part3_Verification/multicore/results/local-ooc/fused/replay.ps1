param(
    [Parameter(Mandatory=$true)][string]$OutputDirectory,
    [string]$SourceRoot=(Join-Path $PSScriptRoot '..\lab\w\a64'),
    [string]$Vivado='F:\Vivado\Vivado\2018.3\bin\vivado.bat'
)
$ErrorActionPreference='Stop'
$manifest=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'manifest.json') -Raw | ConvertFrom-Json
if ($manifest.Count -ne 13) {throw 'Expected 13 RTL sources'}
if (Test-Path -LiteralPath $OutputDirectory) {throw 'Choose a new directory'}
$sources=foreach ($item in $manifest) {
    $relative=($item.path -split '/lab/w/a64/')[-1]
    $inputFile=(Resolve-Path -LiteralPath (Join-Path $SourceRoot $relative)).Path
    if ((Get-FileHash -LiteralPath $inputFile -Algorithm SHA256).Hash -ne $item.sha256) {throw "RTL hash mismatch: $relative"}
    $inputFile.Replace('\','/')
}
New-Item -ItemType Directory -Path $OutputDirectory | Out-Null
Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'run.tcl'),(Join-Path $PSScriptRoot 'clk.xdc') -Destination $OutputDirectory
$sources | Set-Content -LiteralPath (Join-Path $OutputDirectory 'sources.txt') -Encoding ascii
Push-Location -LiteralPath $OutputDirectory
try {
    & $Vivado -mode batch -nojournal -notrace -source run.tcl -log run.log
    if ($LASTEXITCODE -ne 0) {throw "Vivado exit $LASTEXITCODE"}
    if (!(Select-String -LiteralPath run.log -SimpleMatch 'ROUTE_PROBE_COMPLETED' -Quiet)) {throw 'Missing completion record'}
} finally {Pop-Location}
