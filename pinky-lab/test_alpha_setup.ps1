<# PINKY_WIP Alpha 0.2: tests of the unpacked package's launchers on the real launch path (cmd -> Windows PowerShell
   5.1 -> tools\alpha_setup.ps1) with a fake vrpathreg, a fake product folder, a fake APPDATA and a fake process list,
   all inside one test folder. Never touches SteamVR, the real registration or the product config.
   Usage: powershell -NoProfile -ExecutionPolicy Bypass -File test_alpha_setup.ps1 <unpacked package folder> #>
param([Parameter(Mandatory = $true)][string]$Package)
$ErrorActionPreference = 'Stop'
$Package = (Resolve-Path -LiteralPath $Package).ProviderPath
$test = Join-Path ([IO.Path]::GetTempPath()) ('alpha_setup_test_' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $test | Out-Null
$fails = 0
function Check([bool]$ok, [string]$what) {
    if ($ok) { Write-Output "ok    $what" } else { Write-Output "FAIL  $what"; $script:fails++ }
}

# fake vrpathreg: registrations in reg.txt as name|path; adddriver reads the manifest name
$reg = Join-Path $test 'reg.txt'
@'
param([string]$cmd, [string]$path)
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
$reg = Join-Path $root 'reg.txt'
$lines = @(); if (Test-Path $reg) { $lines = @(Get-Content $reg | Where-Object { $_ }) }
switch ($cmd) {
  'show' { "Runtime path = C:\fake\SteamVR"; "External Drivers:"; foreach ($l in $lines) { $n, $p = $l -split '\|', 2; "`t$n : $p" }; exit 0 }
  'removedriver' { $lines = @($lines | Where-Object { ($_ -split '\|', 2)[1].TrimEnd('\') -ne $path.TrimEnd('\') }); Set-Content $reg $lines; exit 0 }
  'adddriver' {
    $name = (Get-Content (Join-Path $path 'driver.vrdrivermanifest') -Raw | ConvertFrom-Json).name
    $lines += "$name|$path"; Set-Content $reg $lines
    if (Test-Path (Join-Path $root 'fail_add')) { Remove-Item (Join-Path $root 'fail_add'); exit 3 }
    exit 0 }
}
exit 9
'@ | Set-Content -LiteralPath (Join-Path $test 'fake_vrpathreg.ps1') -Encoding UTF8
"@`"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe`" -NoProfile -ExecutionPolicy Bypass -File `"%~dp0fake_vrpathreg.ps1`" %*`r`n@exit /b %ERRORLEVEL%" |
    Set-Content -LiteralPath (Join-Path $test 'vrpathreg.cmd') -Encoding ASCII

$product = Join-Path $test 'Program Files\RoyFingerSmoother\driver\roy_finger_smoother'
New-Item -ItemType Directory -Path $product -Force | Out-Null
Copy-Item (Join-Path $Package 'driver\roy_finger_smoother\driver.vrdrivermanifest') $product
$appdata = Join-Path $test 'AppData'
New-Item -ItemType Directory -Path (Join-Path $appdata 'RoyFingerSmoother') -Force | Out-Null
Set-Content -LiteralPath (Join-Path $appdata 'RoyFingerSmoother\config.json') -Value '{"masterEnabled":true}' -Encoding ASCII
# a module folder that shadows Microsoft.PowerShell.Utility and fails, like a PowerShell 7 PSModulePath would
$bad = Join-Path $test 'ps7modules\Microsoft.PowerShell.Utility'
New-Item -ItemType Directory -Path $bad -Force | Out-Null
"@{ ModuleVersion = '9.9'; RootModule = 'missing.dll' }" | Set-Content -LiteralPath (Join-Path $bad 'Microsoft.PowerShell.Utility.psd1')

$env:ROY_PINKY_ALPHA_TEST_ROOT = $test
$env:STEAMVR_VRPATHREG = Join-Path $test 'vrpathreg.cmd'
$env:APPDATA = $appdata
$env:PSModulePath = (Join-Path $test 'ps7modules')
$alpha = Join-Path $Package 'driver\roy_finger_smoother'
$record = Join-Path $test 'state\install_record.json'
$procs = Join-Path $test 'processes.txt'

function Run-Cmd([string]$name) {
    $out = (cmd.exe /c "echo.| `"$(Join-Path $Package $name)`"" 2>&1) -join "`n"
    return [pscustomobject]@{ Code = $LASTEXITCODE; Text = $out }
}
function Reg { return @(Get-Content $reg | Where-Object { $_ }) }

Set-Content $reg @("spacesync|C:\fake\spacesync", "roy_finger_smoother|$product")
'vrserver' | Set-Content $procs
$r = Run-Cmd '1_Install_Alpha.cmd'
Check ($r.Code -ne 0 -and $r.Text -match 'SteamVR' -and @(Reg)[1] -eq "roy_finger_smoother|$product") 'install refused while SteamVR runs, nothing changed'
Remove-Item $procs

$r = Run-Cmd '1_Install_Alpha.cmd'
Check ($r.Code -eq 0) "install succeeds: $($r.Text -replace "`n", ' / ')"
Check (@(Reg).Count -eq 2 -and (Reg) -contains "roy_finger_smoother|$alpha" -and (Reg) -contains 'spacesync|C:\fake\spacesync') 'single Alpha registration, other entries kept'
$rec = Get-Content $record -Raw | ConvertFrom-Json
Check ($rec.State -eq 'installed' -and $rec.OriginalPath -eq $product) 'record keeps the usual location'
Check ((Test-Path (Join-Path $rec.ConfigBackup 'config.json')) -and $rec.ConfigSha256.Length -eq 64) 'config backed up and hashed with .NET (no Get-FileHash)'

$r = Run-Cmd '1_Install_Alpha.cmd'
Check ($r.Code -eq 0 -and $r.Text -match '二重登録はしません' -and @(Reg).Count -eq 2) 'second install does not double-register'

'RoyFingerSmoother' | Set-Content $procs
$r = Run-Cmd '2_Start_Alpha.cmd'
Check ($r.Code -ne 0 -and $r.Text -match '併用しません' -and $r.Text -notmatch 'would start') 'start refused while the product settings app runs'
Remove-Item $procs
$r = Run-Cmd '2_Start_Alpha.cmd'
Check ($r.Code -eq 0 -and $r.Text -match 'would start' -and $r.Text -match '平滑化は続きます') 'start finds this folder registered and states the replacement'
$r = Run-Cmd 'Check_Status.cmd'
Check ($r.Code -eq 0 -and $r.Text -match 'このフォルダーの Alpha') 'status shows the Alpha registration'

'vrserver' | Set-Content $procs
$r = Run-Cmd '3_Restore_Normal.cmd'
Check ($r.Code -ne 0 -and (Reg) -contains "roy_finger_smoother|$alpha") 'restore refused while SteamVR runs'
Remove-Item $procs
$r = Run-Cmd '3_Restore_Normal.cmd'
Check ($r.Code -eq 0 -and (Reg) -contains "roy_finger_smoother|$product" -and @(Reg).Count -eq 2) 'restore returns to the usual location'
Check ($r.Text -match 'SHA-256 一致') 'config compared after restore'
$r = Run-Cmd '3_Restore_Normal.cmd'
Check ($r.Code -eq 0 -and $r.Text -match 'すでに通常版') 'restore is safe to repeat'

# a failed add that still applied: rolled back to the usual location
New-Item -ItemType File (Join-Path $test 'fail_add') | Out-Null
$r = Run-Cmd '1_Install_Alpha.cmd'
$rec = Get-Content $record -Raw | ConvertFrom-Json
Check ($r.Code -ne 0 -and (Reg) -contains "roy_finger_smoother|$product" -and @(Reg).Count -eq 2 -and $rec.State -eq 'recovered') 'failed install rolled back'

# restore failure, then retry: Alpha registered and the record says restore_failed
$r = Run-Cmd '1_Install_Alpha.cmd'
Check ($r.Code -eq 0) 'install again after a rollback'
New-Item -ItemType File (Join-Path $test 'fail_add') | Out-Null
$r = Run-Cmd '3_Restore_Normal.cmd'
$rec = Get-Content $record -Raw | ConvertFrom-Json
Check ($r.Code -ne 0 -and $rec.State -eq 'restore_failed') "restore failure is recorded ($($rec.State))"
$r = Run-Cmd '3_Restore_Normal.cmd'
Check ($r.Code -eq 0 -and (Reg) -contains "roy_finger_smoother|$product" -and @(Reg).Count -eq 2) 'restore retry completes'

# refusals
Set-Content $reg @("roy_finger_smoother|$product", "roy_finger_smoother|C:\other\roy_finger_smoother")
$r = Run-Cmd '1_Install_Alpha.cmd'
Check ($r.Code -ne 0 -and $r.Text -match '二重登録') 'double registration refused'
$other = Join-Path $test 'other_alpha\roy_finger_smoother'
New-Item -ItemType Directory $other -Force | Out-Null
New-Item -ItemType File (Join-Path $other 'PINKY_ALPHA_DRIVER.txt') | Out-Null
Set-Content $reg @("roy_finger_smoother|$other")
$r = Run-Cmd '1_Install_Alpha.cmd'
Check ($r.Code -ne 0 -and @(Reg)[0] -eq "roy_finger_smoother|$other") 'an Alpha registered elsewhere without a record is refused'
Set-Content $reg @()
$r = Run-Cmd '1_Install_Alpha.cmd'
Check ($r.Code -ne 0 -and @(Reg).Count -eq 0) 'no usual registration: refused'

# loaded DLL check (found on the device: a single loaded path was unrolled into a string, so [0] was one letter and
# 2_Start_Alpha.cmd warned "not Alpha" while the Alpha DLL was loaded). Dot-source the script with a fake vrserver.
$dll = Join-Path $Package 'driver\roy_finger_smoother\bin\win64\driver_roy_finger_smoother.dll'
$probe = Join-Path $test 'loaded_probe.ps1'
@"
function Get-Process { [pscustomobject]@{ Modules = @([pscustomobject]@{ ModuleName = 'driver_roy_finger_smoother.dll'; FileName = `$script:Fake }) } }
. '$(Join-Path $Package 'tools\alpha_setup.ps1')'
`$script:Fake = '$dll'; `$a = Get-WrongLoaded
`$script:Fake = 'C:\product\driver_roy_finger_smoother.dll'; `$b = Get-WrongLoaded
function Get-Process { }
`$c = Get-WrongLoaded
"[`$a][`$b][`$c]"
"@ | Set-Content -LiteralPath $probe -Encoding UTF8
$ErrorActionPreference = 'Continue'
$out = & "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File $probe 2>$null
$ErrorActionPreference = 'Stop'
Check ("$out" -eq "[][C:\product\driver_roy_finger_smoother.dll][]") "loaded DLL check: Alpha ok, other warned, none quiet ($out)"

$resolved = (Resolve-Path -LiteralPath $test).ProviderPath
if ((Split-Path -Leaf $resolved) -match '^alpha_setup_test_[0-9a-f]{32}$') { Remove-Item -LiteralPath $resolved -Recurse -Force }
if ($fails) { Write-Output "FAILED: $fails"; exit 1 }
Write-Output 'PASS: alpha setup on the real launch path (mocked vrpathreg)'
