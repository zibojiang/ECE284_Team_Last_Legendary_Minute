param(
    [Parameter(Mandatory=$true)][string]$OutputDirectory,
    [string]$SourceRoot=(Join-Path $PSScriptRoot 'rtl'),
    [string]$Vivado='F:\Vivado\Vivado\2018.3\bin\vivado.bat'
)
$ErrorActionPreference='Stop'
$manifest=Get-Content -LiteralPath (Join-Path $PSScriptRoot 'manifest.json') -Raw | ConvertFrom-Json
if ($manifest.Count -ne 12) {throw 'Expected 12 RTL sources'}
if (Test-Path -LiteralPath $OutputDirectory) {throw 'Choose a new directory'}
$files=Get-ChildItem -LiteralPath $SourceRoot -Filter '*.v' -File -Recurse
$inputs=foreach ($item in $manifest) {
    $name=Split-Path $item.path -Leaf
    $file=$files | Where-Object {
        $_.Name -eq $name -and (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash -eq $item.sha256
    } | Select-Object -First 1
    if (!$file) {throw "No source matching $name and SHA256 $($item.sha256)"}
    $file.FullName
}
New-Item -ItemType Directory -Path $OutputDirectory | Out-Null
$rtl=Join-Path $OutputDirectory 'rtl'
New-Item -ItemType Directory -Path $rtl | Out-Null
Copy-Item -LiteralPath $inputs -Destination $rtl
foreach ($name in 'manifest.json','sources.txt','run.tcl','clk.xdc') {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot $name) -Destination $OutputDirectory
}
Push-Location -LiteralPath $OutputDirectory
try {
    $listed=Get-Content -LiteralPath sources.txt
    if ($listed.Count -ne 12) {throw 'Expected 12 Verilog sources'}
    for ($i=0;$i -lt 12;$i++) {
        if ($listed[$i] -ne $manifest[$i].path -or
            (Get-FileHash -LiteralPath $listed[$i] -Algorithm SHA256).Hash -ne $manifest[$i].sha256) {
            throw "Frozen RTL mismatch at index $i"
        }
    }
    & $Vivado -mode batch -nojournal -notrace -source run.tcl -log run.log
    if ($LASTEXITCODE -ne 0) {throw "Vivado exit $LASTEXITCODE"}
    if (!(Select-String -LiteralPath run.log -SimpleMatch 'ROUTE_PROBE_COMPLETED' -Quiet)) {throw 'Missing completion record'}
} finally {Pop-Location}
