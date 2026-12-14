<# PINKY_WIP Alpha 0.2 test version: install / start / restore for a folder unpacked anywhere (Windows PowerShell 5.1).
   Swaps the single SteamVR registration of roy_finger_smoother between the normal version and this folder's Alpha
   driver, only while SteamVR is stopped, with vrpathreg only. A durable record and a verified copy of the product
   config.json are kept in %LOCALAPPDATA%\RoyPinkyAlpha, so Restore works even if this folder was moved or deleted.
   No registry, openvrpaths.vrpath or Valve file is edited. No app is started or stopped except Start launching the
   Alpha screen. #>
[CmdletBinding()]
param(
    [ValidateSet('Help','Check','Install','Start','Restore','Verify')]
    [string]$Mode = 'Help'
)

$ErrorActionPreference = 'Stop'
$script:Root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$script:AlphaDriver = Join-Path $script:Root 'driver\roy_finger_smoother'
$script:AppExe = Join-Path $script:Root 'app\RoyPinkyAlpha\RoyPinkyAlpha.exe'
$script:DriverName = 'roy_finger_smoother'
$script:Marker = 'PINKY_ALPHA_DRIVER.txt'
$script:StateDir = Join-Path $env:LOCALAPPDATA 'RoyPinkyAlpha'
# Test-only: a test root redirects the state folder and the process list, and only together with a vrpathreg inside it.
$script:TestRoot = $null
if ($env:ROY_PINKY_ALPHA_TEST_ROOT -and $env:STEAMVR_VRPATHREG) {
    $t = [IO.Path]::GetFullPath($env:ROY_PINKY_ALPHA_TEST_ROOT).TrimEnd('\') + '\'
    if ([IO.Path]::GetFullPath($env:STEAMVR_VRPATHREG).StartsWith($t, [StringComparison]::OrdinalIgnoreCase)) {
        $script:TestRoot = $t
        $script:StateDir = Join-Path $t 'state'
    }
}
$script:RecordPath = Join-Path $script:StateDir 'install_record.json'
$script:Replaces = 'この Alpha は通常版の平滑化を含む置き換えドライバーです（通常版を導入済みの方向け）。全体 OFF でも通常版の平滑化は続きます。通常版へ戻すには SteamVR を終了してから 3_Restore_Normal.cmd を実行してください。'

function Say([string]$Text) { Write-Output $Text }

function Normalize-AlphaPath([string]$Path) {
    if (!$Path) { return '' }
    return $Path.Replace('/', '\').TrimEnd('\').ToLowerInvariant()
}

function Get-Sha256([string]$Path) {
    # .NET only: Get-FileHash could not be resolved in a Windows PowerShell child process started from PowerShell 7.
    $sha = [System.Security.Cryptography.SHA256]::Create()
    $stream = [System.IO.File]::OpenRead($Path)
    try { return ([BitConverter]::ToString($sha.ComputeHash($stream))).Replace('-', '') }
    finally { $stream.Dispose(); $sha.Dispose() }
}

function Get-AlphaEntries([string]$Text) {
    $entries = New-Object System.Collections.Generic.List[object]
    $inside = $false
    foreach ($line in ($Text -split "`r?`n")) {
        if ([string]::IsNullOrWhiteSpace($line)) { continue }
        if ($line.Trim() -match '^External Drivers\s*:') { $inside = $true; continue }
        if ($line -notmatch '^\s') { $inside = $false; continue }
        if ($inside) {
            if ($line -notmatch '^\s*(.*?)\s+:\s+(.+?)\s*$') { throw "vrpathreg show の形式が想定外です: $($line.Trim())" }
            $entries.Add([pscustomobject]@{ Name = $Matches[1].Trim(); Path = $Matches[2].Trim() })
        }
    }
    if ($Text -notmatch '(?im)^External Drivers\s*:') { throw 'vrpathreg show に External Drivers がありません。' }
    return $entries.ToArray()
}

function Get-SteamVRProcesses {
    if ($script:TestRoot) {
        $file = Join-Path $script:TestRoot 'processes.txt'
        if (Test-Path -LiteralPath $file) { return @(Get-Content -LiteralPath $file | Where-Object { $_ -and $_ -ne 'RoyFingerSmoother' }) }
        return @()
    }
    $names = @('vrserver','vrmonitor','vrstartup','vrcompositor','vrdashboard')
    return @(Get-Process -Name $names -ErrorAction SilentlyContinue | ForEach-Object ProcessName | Sort-Object -Unique)
}

function Test-ProductScreen {
    # The product settings app (RoyFingerSmoother.exe). Test root: a line 'RoyFingerSmoother' in processes.txt.
    if ($script:TestRoot) {
        $file = Join-Path $script:TestRoot 'processes.txt'
        return ((Test-Path -LiteralPath $file) -and @(Get-Content -LiteralPath $file) -contains 'RoyFingerSmoother')
    }
    return [bool]@(Get-Process -Name 'RoyFingerSmoother' -ErrorAction SilentlyContinue).Count
}

function Assert-SteamVRStopped {
    $running = @(Get-SteamVRProcesses)
    if ($running.Count) { throw ('SteamVR が動いています（' + ($running -join ', ') + '）。SteamVR を通常終了してから、もう一度実行してください。') }
}

function Find-VrPathReg {
    if ($env:STEAMVR_VRPATHREG) {
        if (Test-Path -LiteralPath $env:STEAMVR_VRPATHREG -PathType Leaf) { return $env:STEAMVR_VRPATHREG }
        throw "STEAMVR_VRPATHREG のファイルがありません: $env:STEAMVR_VRPATHREG"
    }
    $candidates = @()
    $vrpath = Join-Path $env:LOCALAPPDATA 'openvr\openvrpaths.vrpath'      # read only
    if (Test-Path -LiteralPath $vrpath) {
        try {
            foreach ($rt in @((Get-Content -LiteralPath $vrpath -Raw -Encoding UTF8 | ConvertFrom-Json).runtime)) {
                if ($rt) { $candidates += (Join-Path $rt 'bin\win64\vrpathreg.exe') }
            }
        } catch { }
    }
    try {
        $steam = (Get-ItemProperty -Path 'HKCU:\Software\Valve\Steam' -Name SteamPath -ErrorAction Stop).SteamPath
        if ($steam) { $candidates += (Join-Path $steam 'steamapps\common\SteamVR\bin\win64\vrpathreg.exe') }
    } catch { }
    $candidates += (Join-Path ${env:ProgramFiles(x86)} 'Steam\steamapps\common\SteamVR\bin\win64\vrpathreg.exe')
    foreach ($c in $candidates) { if (Test-Path -LiteralPath $c -PathType Leaf) { return $c } }
    throw "vrpathreg.exe が見つかりません。SteamVR が別の場所にある場合は、環境変数 STEAMVR_VRPATHREG に vrpathreg.exe の場所を指定してください。"
}

function Invoke-VrPathReg([string[]]$Arguments) {
    $exe = Find-VrPathReg
    $output = & $exe @Arguments 2>&1
    if ($LASTEXITCODE -ne 0) { throw "vrpathreg $($Arguments -join ' ') が失敗しました ($LASTEXITCODE): $($output -join ' ')" }
    return ($output -join "`n")
}

function Get-CurrentEntries { return (Get-AlphaEntries (Invoke-VrPathReg -Arguments @('show'))) }

function Test-AlphaFolder([string]$Path) {
    return (Test-Path -LiteralPath (Join-Path $Path $script:Marker) -PathType Leaf)
}

function Get-Mine($Entries) {
    $mine = @($Entries | Where-Object { $_.Name -eq $script:DriverName })
    if ($mine.Count -gt 1) { throw "$script:DriverName が $($mine.Count) 件登録されています（二重登録）。何も変更していません。" }
    $dups = @($Entries | Group-Object { Normalize-AlphaPath $_.Path } | Where-Object Count -gt 1)
    if ($dups.Count) { throw '同じフォルダーが重複して登録されています。何も変更していません。' }
    return $mine
}

function Get-OtherFingerprint($Entries) {
    return (@($Entries | Where-Object { $_.Name -ne $script:DriverName } | ForEach-Object { "$($_.Name)`t$(Normalize-AlphaPath $_.Path)" }) -join "`n")
}

function Read-Record {
    if (!(Test-Path -LiteralPath $script:RecordPath -PathType Leaf)) { return $null }
    return (Get-Content -LiteralPath $script:RecordPath -Raw -Encoding UTF8 | ConvertFrom-Json)
}

function Write-Record($Record) {
    if (!(Test-Path -LiteralPath $script:StateDir -PathType Container)) { New-Item -ItemType Directory -Path $script:StateDir -Force | Out-Null }
    $tmp = $script:RecordPath + '.tmp'
    $bytes = (New-Object System.Text.UTF8Encoding($false)).GetBytes(($Record | ConvertTo-Json -Depth 8))
    $stream = New-Object System.IO.FileStream($tmp, [IO.FileMode]::Create, [IO.FileAccess]::Write, [IO.FileShare]::None)
    try { $stream.Write($bytes, 0, $bytes.Length); $stream.Flush($true) } finally { $stream.Dispose() }
    if (Test-Path -LiteralPath $script:RecordPath) {
        $previous = $script:RecordPath + '.previous'
        [IO.File]::Replace($tmp, $script:RecordPath, $previous)
    } else { [IO.File]::Move($tmp, $script:RecordPath) }
}

function Set-RegistrationTo([string]$Target) {
    # Reconcile from the observed state, so a command that applied and then reported failure is recoverable by retrying.
    Assert-SteamVRStopped
    $now = Get-CurrentEntries
    $mine = @(Get-Mine $now)
    if ($mine.Count -eq 1 -and (Normalize-AlphaPath $mine[0].Path) -eq (Normalize-AlphaPath $Target)) { return }
    $others = Get-OtherFingerprint $now
    if ($mine.Count -eq 1) { Invoke-VrPathReg -Arguments @('removedriver', $mine[0].Path) | Out-Null }
    $after = Get-CurrentEntries
    if (@(Get-Mine $after).Count -ne 0) { throw '登録の削除を確認できませんでした。' }
    Assert-SteamVRStopped
    Invoke-VrPathReg -Arguments @('adddriver', $Target) | Out-Null
    $after = Get-CurrentEntries
    $mine = @(Get-Mine $after)
    if ($mine.Count -ne 1 -or (Normalize-AlphaPath $mine[0].Path) -ne (Normalize-AlphaPath $Target)) { throw '登録の追加を確認できませんでした。' }
    if ((Get-OtherFingerprint $after) -cne $others) { throw '他のドライバーの登録が変わりました。' }
}

function Backup-ProductConfig {
    $config = Join-Path $env:APPDATA 'RoyFingerSmoother\config.json'
    if (!(Test-Path -LiteralPath $config -PathType Leaf)) { return $null }
    $folder = Join-Path $script:StateDir ('config_backup_' + [DateTime]::Now.ToString('yyyyMMdd_HHmmss_fff'))
    New-Item -ItemType Directory -Path $folder -ErrorAction Stop | Out-Null
    $copy = Join-Path $folder 'config.json'
    Copy-Item -LiteralPath $config -Destination $copy -ErrorAction Stop
    $hash = Get-Sha256 $config
    if ((Get-Sha256 $copy) -ne $hash) { throw "本体設定の退避を確認できませんでした: $folder" }
    return [pscustomobject]@{ Folder = $folder; Sha256 = $hash }
}

function Assert-AlphaFiles {
    foreach ($f in @('driver.vrdrivermanifest', 'bin\win64\driver_roy_finger_smoother.dll', $script:Marker)) {
        if (!(Test-Path -LiteralPath (Join-Path $script:AlphaDriver $f) -PathType Leaf)) { throw "Alpha のファイルが足りません: $f（ZIP をすべて展開してください）" }
    }
    if ($script:AlphaDriver -match '[^\x20-\x7E]') {
        throw "展開先のフォルダー名に日本語などの文字が含まれています。C:\RoyPinkyAlpha のような英数字だけの場所に展開し直してください: $script:Root"
    }
}

function Install-Alpha {
    Assert-SteamVRStopped
    Assert-AlphaFiles
    $record = Read-Record
    if ($record -and $record.State -notin @('restored', 'recovered')) {
        if ((Normalize-AlphaPath $record.AlphaPath) -eq (Normalize-AlphaPath $script:AlphaDriver) -and $record.State -eq 'installed') {
            $mine = @(Get-Mine (Get-CurrentEntries))
            if ($mine.Count -eq 1 -and (Normalize-AlphaPath $mine[0].Path) -eq (Normalize-AlphaPath $script:AlphaDriver)) {
                Say 'Alpha はすでに導入済みです（二重登録はしません）。'
                return
            }
        }
        throw "前回の導入記録（状態: $($record.State)）が残っています。先に 3_Restore_Normal.cmd で通常版に戻してください。"
    }
    $entries = Get-CurrentEntries
    $mine = @(Get-Mine $entries)
    if ($mine.Count -ne 1) { throw "通常版の $script:DriverName が登録されていません（$($mine.Count) 件）。Finger Smoother を通常どおり導入してから実行してください。" }
    $original = $mine[0].Path
    if ((Normalize-AlphaPath $original) -eq (Normalize-AlphaPath $script:AlphaDriver) -or (Test-AlphaFolder $original)) {
        throw "現在の登録が Alpha を指しています（$original）。導入記録がないため自動では戻せません。README の「手動で戻す」を見てください。"
    }
    $backup = Backup-ProductConfig
    $record = [ordered]@{
        Version = 'Alpha 0.2'; State = 'prepared'; Started = [DateTime]::UtcNow.ToString('o')
        OriginalPath = $original; AlphaPath = $script:AlphaDriver
        OtherEntries = (Get-OtherFingerprint $entries)
        ConfigBackup = $(if ($backup) { $backup.Folder } else { $null }); ConfigSha256 = $(if ($backup) { $backup.Sha256 } else { $null })
        Installed = $null; Restored = $null; Failure = $null; RecoveryFailure = $null
    }
    Write-Record $record
    try {
        $record.State = 'installing'; Write-Record $record
        Set-RegistrationTo $script:AlphaDriver
        $record.State = 'installed'; $record.Installed = [DateTime]::UtcNow.ToString('o'); Write-Record $record
        Say 'Alpha を登録しました。SteamVR を起動してから 2_Start_Alpha.cmd を実行してください。'
        Say "通常版の登録場所: $original"
    } catch {
        $failure = $_.Exception.Message
        $record.Failure = $failure
        try {
            Set-RegistrationTo $original
            $record.State = 'recovered'
        } catch {
            $record.State = 'recovery_failed'; $record.RecoveryFailure = $_.Exception.Message
            try { Write-Record $record } catch { }
            throw "導入に失敗し、元に戻すこともできませんでした: $failure / $($record.RecoveryFailure)。SteamVR を止めたまま 3_Restore_Normal.cmd をもう一度実行してください。"
        }
        try { Write-Record $record } catch { }
        throw "導入に失敗したため、通常版の登録に戻しました: $failure"
    }
}

function Restore-Normal {
    Assert-SteamVRStopped
    $record = Read-Record
    if (!$record) { throw "導入記録がありません（$script:RecordPath）。登録は変更していません。README の「手動で戻す」を見てください。" }
    if ($record.State -eq 'restored') {
        $mine = @(Get-Mine (Get-CurrentEntries))
        if ($mine.Count -eq 1 -and (Normalize-AlphaPath $mine[0].Path) -eq (Normalize-AlphaPath $record.OriginalPath)) {
            Say "すでに通常版に戻っています: $($record.OriginalPath)"
            return
        }
    }
    if (!(Test-Path -LiteralPath $record.OriginalPath -PathType Container)) { throw "通常版のフォルダーが見つかりません: $($record.OriginalPath)。登録は変更していません。" }
    $record.State = 'restoring'
    try { Write-Record $record } catch { Write-Warning '記録の更新に失敗しましたが、復旧を続けます。' }
    try {
        Set-RegistrationTo $record.OriginalPath
        if ((Get-OtherFingerprint (Get-CurrentEntries)) -cne $record.OtherEntries) { Write-Warning '他のドライバーの登録が導入時と違います。確認してください。' }
        $record.State = 'restored'; $record.Restored = [DateTime]::UtcNow.ToString('o'); $record.Failure = $null
        Write-Record $record
        Say "通常版の登録に戻しました: $($record.OriginalPath)"
    } catch {
        $record.State = 'restore_failed'; $record.Failure = $_.Exception.Message
        try { Write-Record $record } catch { }
        throw "通常版に戻せませんでした: $($record.Failure)。SteamVR を止めたまま 3_Restore_Normal.cmd をもう一度実行してください。"
    }
    $current = Join-Path $env:APPDATA 'RoyFingerSmoother\config.json'
    if ($record.ConfigSha256) {
        try {
            if ((Get-Sha256 $current) -eq $record.ConfigSha256) { Say '本体の設定ファイルは導入前と同じです（SHA-256 一致）。' }
            else { Say "本体の設定ファイルが導入前と違います（本体の画面で変えた場合は正常です）。導入前の写し: $($record.ConfigBackup)" }
        } catch { Write-Warning "本体の設定ファイルを照合できませんでした。導入前の写し: $($record.ConfigBackup)" }
    }
}

function Get-LoadedDriverPaths {
    $server = @(Get-Process -Name 'vrserver' -ErrorAction SilentlyContinue)
    # PINKY_WIP: callers wrap the result in @() (a one-element array is unrolled into a plain string on return)
    if ($server.Count -ne 1) { return }
    return @($server[0].Modules | Where-Object ModuleName -eq 'driver_roy_finger_smoother.dll' | ForEach-Object FileName)
}

function Get-WrongLoaded {
    # The loaded copy of the driver when it is not exactly this folder's Alpha DLL; nothing when it is or is unknown.
    $loaded = @(Get-LoadedDriverPaths)
    $dll = Join-Path $script:AlphaDriver 'bin\win64\driver_roy_finger_smoother.dll'
    if ($loaded.Count -and ($loaded.Count -ne 1 -or (Normalize-AlphaPath $loaded[0]) -ne (Normalize-AlphaPath $dll))) {
        return ($loaded -join ', ')
    }
}

function Show-Check {
    $record = Read-Record
    $running = @(Get-SteamVRProcesses)
    Say ('SteamVR: ' + $(if ($running.Count) { '起動中' } else { '停止中' }))
    $mine = @(Get-Mine (Get-CurrentEntries))
    foreach ($m in $mine) {
        $kind = if ((Normalize-AlphaPath $m.Path) -eq (Normalize-AlphaPath $script:AlphaDriver)) { 'このフォルダーの Alpha' }
                elseif (Test-AlphaFolder $m.Path) { '別の場所の Alpha' } else { '通常版' }
        Say "登録: $kind  $($m.Path)"
    }
    if (!$mine.Count) { Say "登録: $script:DriverName なし" }
    if ($record) { Say "導入記録: $($record.State)  通常版 $($record.OriginalPath)" } else { Say '導入記録: なし' }
    if ($running.Count -and !$script:TestRoot) {
        $loaded = @(Get-LoadedDriverPaths)
        if ($loaded.Count) { Say "読み込み中の DLL: $($loaded -join ', ')" }
    }
}

function Start-AlphaApp {
    $record = Read-Record
    $mine = @(Get-Mine (Get-CurrentEntries))
    if (!$record -or $record.State -ne 'installed' -or $mine.Count -ne 1 -or
        (Normalize-AlphaPath $mine[0].Path) -ne (Normalize-AlphaPath $script:AlphaDriver)) {
        throw 'このフォルダーの Alpha が登録されていません。SteamVR を終了し、1_Install_Alpha.cmd を先に実行してください。'
    }
    if (@(Get-SteamVRProcesses).Count -and !$script:TestRoot) {
        $wrong = Get-WrongLoaded
        if ($wrong) { Write-Warning "SteamVR が Alpha ではない DLL を読み込んでいます（$wrong）。SteamVR を再起動してください。" }
    } else { Say 'SteamVR が起動していません。起動すると画面に入力が表示されます。' }
    if (Test-ProductScreen) {
        throw ('本体の設定アプリ（RoyFingerSmoother）が起動中です。Alpha とは併用しません。本体の設定アプリを閉じてから、' +
               'もう一度 2_Start_Alpha.cmd を実行してください（Alpha の画面は開いていません）。')
    }
    Say $script:Replaces
    if (!(Test-Path -LiteralPath $script:AppExe -PathType Leaf)) { throw "画面のプログラムがありません: $script:AppExe" }
    if ($script:TestRoot) { Say "test: would start $script:AppExe"; return }
    Start-Process -FilePath $script:AppExe -WorkingDirectory (Split-Path -Parent $script:AppExe) | Out-Null
    Say 'Alpha の画面を起動しました。'
}

function Show-Help {
    Say @'
Roy 薬指・小指アシスト Alpha 0.2（試験版・PINKY_WIP）
  1_Install_Alpha.cmd   SteamVR 停止中に、通常版の登録をこのフォルダーの Alpha に入れ替えます。
  2_Start_Alpha.cmd     Alpha の画面を開きます（SteamVR 起動後）。
  3_Restore_Normal.cmd  SteamVR 停止中に、通常版の登録に戻します。失敗したら、もう一度実行できます。
  Check_Status.cmd      今の登録と記録を表示します（何も変更しません）。
'@
}

if ($MyInvocation.InvocationName -ne '.') {
    try {
        switch ($Mode) {
            'Help' { Show-Help }
            'Check' { Show-Check }
            'Install' { Install-Alpha }
            'Start' { Start-AlphaApp }
            'Restore' { Restore-Normal }
            'Verify' {
                $loaded = @(Get-LoadedDriverPaths)
                if (!$loaded.Count) { throw 'SteamVR（vrserver）が起動していないか、DLL を確認できません。' }
                Say "読み込み中の DLL: $($loaded -join ', ')"
            }
        }
        exit 0
    } catch {
        Write-Host ('エラー: ' + $_.Exception.Message) -ForegroundColor Red
        exit 1
    }
}
