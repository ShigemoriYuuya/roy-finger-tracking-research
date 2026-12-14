# PINKY_WIP: run one probe take, then analyze exactly the file that this run created.
# Never picks "the newest file", so a failed run cannot be mistaken for an earlier take.
# Usage: .\run_probe.ps1 observe left | .\run_probe.ps1 record right | .\run_probe.ps1 trial left both
#        .\run_probe.ps1 pinky left | .\run_probe.ps1 splay right | .\run_probe.ps1 extend left
#        .\run_probe.ps1 trialr0 right   (PINKY_WIP 02C: right hand, Range 0 only; held until approved)
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [ValidateSet('observe', 'record', 'trial', 'trialr0', 'pinky', 'splay', 'extend')][string]$Op,
    [Parameter(Mandatory = $true, Position = 1)][ValidateSet('left', 'right')][string]$Hand,
    [Parameter(Position = 2)][ValidateSet('both', 'with', 'without')][string]$Ranges,
    [string]$Probe,
    [string]$Runs,
    [string]$Python = 'python'
)
$ErrorActionPreference = 'Stop'
# PINKY_WIP 02A P1: resolve defaults after param(). Under Windows PowerShell 5.1 $PSScriptRoot can be empty
# while default values are evaluated, which stopped the script in Join-Path before the probe started.
$root = $PSScriptRoot
if (-not $root) { $root = Split-Path -Parent $MyInvocation.MyCommand.Path }
if (-not $Probe) { $Probe = Join-Path $root 'out\build\Release\pinky_probe.exe' }
if (-not $Runs) { $Runs = Join-Path $root 'runs' }
$probeArgs = @($Op, $Hand)
if ($Op -eq 'trial') {
    if (-not $Ranges) { throw 'trial needs both, with or without.' }
    $probeArgs += $Ranges
} elseif ($Op -eq 'trialr0') {
    # PINKY_WIP 02C: the probe refuses these too; stop here so no run is attempted.
    if ($Hand -ne 'right' -or $Ranges) { throw 'trialr0 takes only the right hand and no range argument.' }
} elseif ($Ranges) {
    throw 'Only trial takes a range argument.'
}

$seen = New-Object System.Collections.Generic.List[string]
& $Probe @probeArgs | ForEach-Object { $seen.Add([string]$_); Write-Host $_ }
$code = $LASTEXITCODE

$name = $null
foreach ($line in $seen) {
    if ($line -match '^Saving (\S+\.jsonl)\. ') { $name = $Matches[1] }
}
if (-not $name) {
    Write-Host "RESULT: probe exit $code, no run file was created by this run. Nothing analyzed."
    if ($code -eq 0) { exit 1 }
    exit $code
}
$file = Join-Path $Runs $name
if (-not (Test-Path -LiteralPath $file)) {
    Write-Host "RESULT: probe exit $code, but $name is missing from $Runs. Nothing analyzed."
    exit 1
}
if ($code -ne 0) {
    Write-Host "RESULT: probe exit $code. $name is kept for diagnosis only; it is not a valid take."
} else {
    Write-Host "RESULT: probe exit 0. Analyzing $name"
}
& $Python (Join-Path $root 'analyze.py') $file
if ($code -ne 0) { exit $code }
exit $LASTEXITCODE
