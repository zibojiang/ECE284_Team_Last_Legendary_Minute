param(
    [Parameter(Mandatory=$true,ParameterSetName='Run')][string]$OutputDirectory,
    [Parameter(Mandatory=$true,ParameterSetName='Check')][switch]$VerifyOnly,
    [string]$SourceRoot=(Join-Path $PSScriptRoot 'rtl'),
    [string]$Vivado='F:\Vivado\Vivado\2018.3\bin\vivado.bat'
)
$ErrorActionPreference='Stop'
$manifest=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'manifest.json') -Raw | ConvertFrom-Json
if ($manifest.Count -ne 11) {throw 'Expected 11 RTL sources'}
$files=Get-ChildItem -LiteralPath $SourceRoot -Filter '*.v' -File -Recurse
$inputs=foreach ($item in $manifest) {
    $name=Split-Path $item.path -Leaf
    $file=$files | Where-Object {
        $_.Name -eq $name -and (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash -eq $item.sha256
    } | Select-Object -First 1
    if (!$file) {throw "No source matching $name and SHA256 $($item.sha256)"}
    $file.FullName
}
$listed=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'sources.txt')
if ($listed.Count -ne $manifest.Count) {throw 'Unexpected source count'}
for ($i=0;$i -lt $manifest.Count;$i++) {
    if ($listed[$i] -cne $manifest[$i].path -or $listed[$i] -cne ('rtl/' + (Split-Path $inputs[$i] -Leaf))) {
        throw "Source order or path mismatch at index $i"
    }
}
if ($VerifyOnly) {
    Write-Output "Verified all 11 RTL sources by SHA-256"
    return
}
if (Test-Path -LiteralPath $OutputDirectory) {throw 'Choose a new directory'}
New-Item -ItemType Directory -Path $OutputDirectory | Out-Null
$rtl=Join-Path $OutputDirectory 'rtl'
New-Item -ItemType Directory -Path $rtl | Out-Null
Copy-Item -LiteralPath $inputs -Destination $rtl
foreach ($name in 'manifest.json','sources.txt','run.tcl','clk.xdc','summarize.py','replay.ps1') {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $OutputDirectory
}
Push-Location -LiteralPath $OutputDirectory
try {
    $listed=Get-Content -LiteralPath sources.txt
    if ($listed.Count -ne 11) {throw 'Expected 11 Verilog sources'}
    for ($i=0;$i -lt 11;$i++) {
        if ($listed[$i] -ne $manifest[$i].path -or
            (Get-FileHash -LiteralPath $listed[$i] -Algorithm SHA256).Hash -ne $manifest[$i].sha256) {
            throw "Frozen RTL mismatch at index $i"
        }
    }
    foreach ($source in $listed) {(Get-Item -LiteralPath $source).IsReadOnly=$true}
    & $Vivado -mode batch -nojournal -notrace -source run.tcl -log run.log
    if ($LASTEXITCODE -ne 0) {throw "Vivado exit $LASTEXITCODE"}
    if (!(Select-String -LiteralPath run.log -SimpleMatch 'ROUTE_PROBE_COMPLETED' -Quiet)) {throw 'Missing completion record'}
} finally {Pop-Location}
