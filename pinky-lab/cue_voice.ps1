# PINKY_WIP 02B: spoken cues for a take, for an author wearing the headset who cannot see the probe console.
# Separate process: it never touches the probe, the driver or the channel; it only reads the run file.
# PINKY_WIP 02C (REVIEW_OPUS_5_5_02B 5): trial cues keep the same pose until 57 s, as the probe screen says.
# PINKY_WIP 02D (REVIEW_OPUS_5_5_02C 1.2): the explanation and the start are separated.
#   1. This script shows the whole explanation on screen and speaks it to the end (not cut off).
#   2. It then says that it is ready and waits. The author forms pose A and says so; only then does the
#      operator start run_probe.ps1. Nothing waits inside the probe's measuring loop.
#   3. Time zero is the run file's creation time. Each cue is spoken at its time from zero.
#   4. If the run file gets its end record early (aborted) or stops growing for 1.5 s, the cues stop and
#      the author is told to relax. Ctrl+C in this window also stops the voice at once.
#   PINKY_WIP 02E (REVIEW_OPUS_5_5_02D 3, 4.4): a run file created before the ready announcement (the probe
#   was started during the explanation) is refused: no cue is spoken for it and the take is not used (exit 3).
#   Stops are told apart in the log: "PROBE SIDE STOPPED" (early end record or a stalled file, exit 2) and
#   "CUE SIDE STOPPED" (this script was interrupted, e.g. Ctrl+C; the probe is not stopped by that).
#   Exit codes: 0 all cues spoken, 1 no run file, 2 probe side stopped, 3 run file refused.
#   -Log writes every event (explanation start/end, ready, file creation and detection, each cue, end) with
#   local wall-clock time in milliseconds, all from the same clock.
# PINKY_WIP 02I (REVIEW_OPUS_5_5_02H 4): 'calib' speaks the cues of the 10 s calibration take for the existing
#   record method without replay (run_probe.ps1 record <hand>, 30 s). Open and hold, then from 3 s open / close
#   repeatedly, from 14.5 s open and hold. (02I: window on row t [4.5 s, 14.5 s); replaced in 02J below) by
#   assist_capture.py; nothing here moves it. Not run in 02I (offline only).
# PINKY_WIP 02J (REVIEW_OPUS_5_5_02I 2.3): 'calib' has its own branch below; every other kind is unchanged.
#   - One new log per run: -Log is required and must not exist yet. Each line carries the 32-bit tick of the same
#     monotonic clock as the probe's start (GetTickCount; the probe's file name ends with its GetTickCount64 start).
#   - Cues are requested at the probe's start + schedule on that tick clock, not on the file's creation time:
#     0 ms open and hold, 3 s keep it open and get ready, 4.5 s start, 14.5 s open and hold, 20 s hold, 28 s end.
#     The analysis window is driver.ms [4.5 s, 14.5 s); the file detection delay is logged, the window never moves.
#   - Refused (exit 3): the probe started before the ready announcement, a record file of the other hand, or more
#     than one new record file. Probe side stopped (exit 2): an end record before the last cue, a stalled file or
#     no complete end record after it. END complete is written only after the probe's complete end record.
#   - -Runs and -AudioOut are for isolated checks only (a temporary runs folder; the voice into a WAV file).
# Usage: .\cue_voice.ps1 trial|fist|trialr0|splay|extend|pinky left|right [-Regrip] [-Log <file>]
#        .\cue_voice.ps1 calib left|right -Log <new file> [-Regrip] [-Runs <folder>] [-AudioOut <new .wav>]
#        .\cue_voice.ps1 test
param(
    [Parameter(Mandatory = $true, Position = 0)][ValidateSet('trial', 'fist', 'trialr0', 'splay', 'extend', 'pinky', 'calib', 'test')][string]$Kind,
    [Parameter(Position = 1)][ValidateSet('left', 'right')][string]$Hand = 'left',
    [switch]$Regrip,
    [string]$Log,
    [int]$WaitSeconds = 300,
    [string]$Runs,
    [string]$AudioOut
)
$ErrorActionPreference = 'Stop'
if ($Kind -eq 'trialr0' -and $Hand -ne 'right') { throw 'trialr0 is for the right hand only.' }
if ($Kind -ne 'calib' -and ($Runs -or $AudioOut)) { throw '-Runs and -AudioOut are for calib only.' }
if ($Kind -eq 'calib') {
    if (-not $Log) { throw 'calib needs -Log <new file>: one new log for every run.' }
    if (Test-Path -LiteralPath $Log) { throw "calib log already exists: $Log. Use a new file for every run." }
    if ($AudioOut -and (Test-Path -LiteralPath $AudioOut)) { throw "audio file already exists: $AudioOut" }
}
Add-Type -AssemblyName System.Speech
$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
try { $voice.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::Female, [System.Speech.Synthesis.VoiceAge]::Adult, 0, [Globalization.CultureInfo]'ja-JP') } catch {}
$voice.Rate = 1
$side = if ($Hand -eq 'right') { '右手' } else { '左手' }

function Write-Event([string]$what, [datetime]$at = (Get-Date)) {
    $line = '{0} {1}' -f $at.ToString('yyyy-MM-ddTHH:mm:ss.fff'), $what
    Write-Host $line
    if ($Log) { Add-Content -LiteralPath $Log -Value $line -Encoding UTF8 }
}

if ($Kind -eq 'test') { $voice.Speak('音声の合図のテストです。聞こえたら、聞こえた、と送ってください。'); return }

if ($Kind -eq 'calib') {
    # PINKY_WIP 02J: the calibration observation take (REVIEW_OPUS_5_5_02I 2.3). See the header.
    # .NET resolves relative paths against the process folder, not the PowerShell location
    if (-not [IO.Path]::IsPathRooted($Log)) { $Log = Join-Path (Get-Location).Path $Log }
    if ($AudioOut -and -not [IO.Path]::IsPathRooted($AudioOut)) { $AudioOut = Join-Path (Get-Location).Path $AudioOut }
    if ($AudioOut) { $voice.SetOutputToWaveFile($AudioOut) }
    if (-not $Runs) { $Runs = Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) 'runs' }
    function Get-Tick { ([int64][Environment]::TickCount) -band 4294967295 }
    function Get-Rel([int64]$tick, [int64]$start) {
        $d = ($tick - ($start % 4294967296)) % 4294967296
        if ($d -lt 0) { $d += 4294967296 }
        if ($d -ge 2147483648) { $d -= 4294967296 }
        return $d
    }
    $utf8 = New-Object System.Text.UTF8Encoding($false)
    function Write-Calib([string]$what, [int64]$tick = -1) {
        # Shared append with a short retry: a reader (or a scanner) holding the log never stops the cues (02J).
        if ($tick -lt 0) { $tick = Get-Tick }
        $line = '{0} tick={1} {2}' -f (Get-Date).ToString('yyyy-MM-ddTHH:mm:ss.fff'), $tick, $what
        Write-Host $line
        $bytes = $utf8.GetBytes($line + "`r`n")
        for ($try = 0; ; $try++) {
            try {
                $fs = [IO.File]::Open($Log, 'Append', 'Write', 'ReadWrite')
                try { $fs.Write($bytes, 0, $bytes.Length) } finally { $fs.Dispose() }
                break
            } catch [IO.IOException] {
                if ($try -ge 40) { throw }
                Start-Sleep -Milliseconds 5
            }
        }
    }
    function Get-EndRecordC($path) {
        # Same as Get-EndRecord below (defined later for the other kinds): the last 8 KB, without locking the probe.
        $fs = [IO.File]::Open($path, 'Open', 'Read', 'ReadWrite')
        try {
            $n = [Math]::Min(8192, $fs.Length)
            [void]$fs.Seek(-$n, 'End')
            $buf = New-Object byte[] $n
            [void]$fs.Read($buf, 0, $n)
            $tail = [Text.Encoding]::UTF8.GetString($buf)
            if ($tail -match '\{"end":"(\w+)"') { return $Matches[1] }
            return $null
        } finally { $fs.Dispose() }
    }
    function Stop-Calib([string]$event, [string]$say, [int]$code) {
        $voice.SpeakAsyncCancelAll()
        Write-Calib $event
        $voice.Speak($say)
        $voice.Dispose()
        exit $code
    }
    # Each cue's audible part ends before the next cue (capture_e2e.py durations): the 3 s cue within 1.5 s.
    $cueC = @(@(0, "$side。開いて保持"), @(3000, '開いたまま準備'), @(4500, '開始'),
              @(14500, '開いて、保持'), @(20000, 'そのまま保持'), @(28000, '終了です。力を抜いて'))
    $explainC = @("$($side)の校正の試験です。いつもの持ち方で、最初は自然に開いたまま保持します。",
                  '3秒で、開いたまま準備、4秒半で、開始、の合図があります。準備の間は、まだ握りません。',
                  '開始の合図で、開く、握る、を自然な速さで3往復ほど繰り返し、最後は開きます。薬指と小指も一緒に動かします。',
                  '14秒半の、開いて保持、の合図からは、開いたまま保持します。28秒で終了の合図があります。',
                  '画面の表示ではなく、この音声の合図だけに従ってください。')
    if ($Regrip) { $explainC = @('コントローラーを一度手から離して、握り直してください。') + $explainC }
    $readyC = '説明は以上です。自然に開いた姿勢を作って、準備ができたら知らせてください。計測の開始を待ちます。'
    $mine = "^record_$($Hand)_3_(\d+)\.jsonl$"
    $before = @(Get-ChildItem -Path $Runs -Filter 'record_*.jsonl' -ErrorAction SilentlyContinue | ForEach-Object Name)
    Write-Calib "CALIB BEGIN hand=$Hand log=$(Split-Path -Leaf $Log) runs=$(if ($PSBoundParameters.ContainsKey('Runs')) { 'isolated' } else { 'default' }) audio=$(if ($AudioOut) { 'file' } else { 'speaker' })"
    Write-Host '----- explanation (shown before the probe is started) -----'
    $explainC | ForEach-Object { Write-Host $_ }
    Write-Host $readyC
    Write-Host '-----------------------------------------------------------'
    Write-Calib 'explanation start'
    foreach ($sentence in $explainC) { $voice.Speak($sentence) }
    Write-Calib 'explanation end'
    $voice.Speak($readyC)
    $readyTick = Get-Tick
    Write-Calib 'READY: start run_probe.ps1 record only after the author has formed the open pose and said so' $readyTick

    $deadline = (Get-Date).AddSeconds($WaitSeconds)
    $file = $null
    while (-not $file -and (Get-Date) -lt $deadline) {
        $new = @(Get-ChildItem -Path $Runs -Filter 'record_*.jsonl' -ErrorAction SilentlyContinue |
                 Where-Object { $before -notcontains $_.Name })
        if ($new.Count -gt 1) {
            Stop-Calib "REFUSED: $($new.Count) new record files ($(($new | ForEach-Object Name) -join ', ')); takes are never mixed" '記録が二つ以上あります。この記録は使いません。力を抜いてください。' 3
        }
        if ($new.Count -eq 1) {
            if ($new[0].Name -notmatch $mine) {
                Stop-Calib "REFUSED: the new record file $($new[0].Name) is not a $Hand take" '別の手の記録です。この記録は使いません。力を抜いてください。' 3
            }
            $file = $new[0]
        } else { Start-Sleep -Milliseconds 5 }
    }
    if (-not $file) { Write-Calib "CUE SIDE: no run file appeared within $WaitSeconds s"; $voice.Speak('計測が始まりませんでした'); $voice.Dispose(); exit 1 }
    if ($file.Name -notmatch $mine) { throw 'internal: run file name changed' }
    $start = [int64]$Matches[1]
    $detect = Get-Rel (Get-Tick) $start
    Write-Calib "run file created ($($file.Name)) start=$start created=$($file.CreationTime.ToString('yyyy-MM-ddTHH:mm:ss.fff'))"
    Write-Calib "run file detected +$detect ms after the probe start"
    $readyRel = Get-Rel $readyTick $start
    if ($readyRel -ge 0) {
        Stop-Calib "REFUSED: the probe started $readyRel ms before the ready announcement; no cue is spoken and the take is not used" '説明の途中で計測が始まりました。この記録は使いません。力を抜いてください。' 3
    }
    $state, $size, $grew, $check = 'running', -1, 0, -1000
    try {
        foreach ($cue in $cueC) {
            while ((Get-Rel (Get-Tick) $start) -lt $cue[0]) {
                Start-Sleep -Milliseconds 5
                $rel = Get-Rel (Get-Tick) $start
                if ($rel - $check -lt 200) { continue }
                $check = $rel
                $result = Get-EndRecordC $file.FullName
                $now = (Get-Item -LiteralPath $file.FullName).Length
                if ($now -ne $size) { $size, $grew = $now, $rel }
                $others = @(Get-ChildItem -Path $Runs -Filter 'record_*.jsonl' -ErrorAction SilentlyContinue |
                            Where-Object { $before -notcontains $_.Name -and $_.Name -ne $file.Name })
                if ($others.Count) {
                    $state = 'refused'
                    Stop-Calib "REFUSED: another record file appeared during the take ($(($others | ForEach-Object Name) -join ', ')); takes are never mixed" '別の記録が始まりました。この記録は使いません。力を抜いてください。' 3
                }
                if ($result -or $rel - $grew -gt 1500) {
                    $why = if ($result) { "end record '$result'" } else { 'file stopped growing for 1.5 s' }
                    $state = 'probe stopped'
                    Stop-Calib "PROBE SIDE STOPPED before the $($cue[0]) ms cue: $why" '計測が止まりました。力を抜いてください。' 2
                }
            }
            $cut = $voice.State -eq [System.Speech.Synthesis.SynthesizerState]::Speaking
            $voice.SpeakAsyncCancelAll()
            $tick = Get-Tick
            [void]$voice.SpeakAsync($cue[1])
            Write-Calib ('cue {0} ms request +{1} ms{2}: {3}' -f $cue[0], (Get-Rel $tick $start), $(if ($cut) { ' (the synthesizer was still busy, possibly with trailing silence)' } else { '' }), $cue[1]) $tick
        }
        # The probe ends the take at 30 s. END complete only after its complete end record.
        $result = $null
        while (-not $result -and (Get-Rel (Get-Tick) $start) -lt 33000) {
            Start-Sleep -Milliseconds 50
            $result = Get-EndRecordC $file.FullName
        }
        if ($result -ne 'complete') {
            $state = 'probe stopped'
            Write-Calib "PROBE SIDE STOPPED after the last cue: end record '$result'"
            exit 2
        }
        Start-Sleep -Seconds 2
        $state = 'complete'
        Write-Calib 'END complete: the probe wrote its complete end record'
    } finally {
        if ($state -eq 'running') { Write-Calib 'CUE SIDE STOPPED: cue_voice was interrupted before its end; the probe is not stopped by this' }
        $voice.Dispose()
    }
    exit 0
}

$hold = 'そのまま保持'
$off = '再生を止めました。終了の合図まで、同じ姿勢を保持'
$end = '終了です。力を抜いて'
$cues = switch ($Kind) {
    'trial' { @(@(0, "$side。自然に開いて"), @(4000, '強く握って'), @(8000, '人差し指だけ伸ばして、中指と薬指は握ったまま。' + $hold),
               @(24000, $hold), @(40000, $hold), @(54000, $off), @(57000, $end)) }
    'fist'  { @(@(0, "$side。自然に開いて"), @(4000, '強く握って'), @(8000, '拳にして。' + $hold),
               @(24000, $hold), @(40000, $hold), @(54000, $off), @(57000, $end)) }
    'trialr0' { @(@(0, '小指を開いて、保持'), @(4000, '小指だけ閉じて、保持'), @(8000, '小指を閉じたまま保持。まだ再生しません'),
               @(24000, $hold), @(40000, $hold), @(54000, $off), @(57000, $end)) }
    'splay' { @(@(0, "$side。自然に開いて"), @(4000, '握って'), @(8000, '自然に開いて'), @(12000, '曲げずに横に開いて'),
               @(16000, '自然な開きに戻して'), @(20000, '曲げずに横に開いて'), @(24000, '自然な開きに戻して、保持'), @(30000, '終了です')) }
    'extend' { @(@(0, "$side。自然に開いて"), @(4000, '握って'), @(8000, '自然に開いて'), @(12000, '軽く反らして'),
               @(16000, '自然な開きに戻して'), @(20000, '軽く反らして'), @(24000, '自然な開きに戻して、保持'), @(30000, '終了です')) }
    'pinky' { @(@(0, '小指を開いたまま'), @(4000, '手はそのまま、小指だけ閉じて'),
               @(8000, '小指を開いて'), @(12000, '小指を閉じて'), @(16000, '小指を開いて'), @(20000, '小指を閉じて'),
               @(24000, '小指を開いて、保持'), @(30000, '終了です。力を抜いて')) }
}
# The whole explanation, shown and spoken before the probe is started. Each line is one spoken sentence.
$grip = '人差し指を伸ばし、中指と薬指はグリップに押し付けたまま、最後まで動かしません。'
$explain = switch ($Kind) {
    'pinky'   { @("$($side)の小指だけの試験です。", $grip,
                  '最初の4秒は、小指を開いたまま保持します。',
                  '次の合図で、手はそのままにして、小指だけを閉じます。',
                  'その後は4秒ごとの合図で、小指を開く、閉じるを繰り返し、最後は開いたまま保持します。',
                  '30秒で、終了の合図があります。') }
    'trialr0' { @('右手、レンジゼロだけの試験です。', $grip,
                  '最初の4秒は小指を開き、次の4秒で小指だけを閉じます。',
                  'その後は、小指を閉じたまま、57秒の終了の合図まで保持します。途中で再生が切り替わっても、手は動かしません。') }
    'trial'   { @("$($side)の試験です。最初の4秒は自然に開き、次の4秒は強く握ります。",
                  'その後は、人差し指だけを伸ばし、中指と薬指を握ったまま、57秒の終了の合図まで保持します。') }
    'fist'    { @("$($side)の拳の試験です。最初の4秒は自然に開き、次の4秒は強く握ります。",
                  'その後は、拳のまま、57秒の終了の合図まで保持します。') }
    'splay'   { @("$($side)の横開きの試験です。開く、握る、開くの後、指を曲げずに横に開く、戻すを2回行います。30秒で終わります。") }
    'extend'  { @("$($side)の反りの試験です。開く、握る、開くの後、指を軽く反らす、戻すを2回行います。30秒で終わります。") }
}
if ($Regrip) { $explain = @('コントローラーを一度手から離して、握り直してください。') + $explain }
$first = if ($Kind -in 'pinky', 'trialr0') { '小指を開いた姿勢' } else { '最初の姿勢' }
$ready = "説明は以上です。$($first)を作って、準備ができたら知らせてください。計測の開始を待ちます。"

$op = switch ($Kind) { 'fist' { 'trial' } default { $Kind } }
$runs = Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) 'runs'
$pattern = "$op`_$Hand`_*.jsonl"
$before = @(Get-ChildItem -Path $runs -Filter $pattern -ErrorAction SilentlyContinue | ForEach-Object Name)

Write-Host '----- explanation (shown before the probe is started) -----'
$explain | ForEach-Object { Write-Host $_ }
Write-Host $ready
Write-Host '-----------------------------------------------------------'
Write-Event "explanation start ($Kind $Hand)"
foreach ($sentence in $explain) { $voice.Speak($sentence) }
Write-Event 'explanation end'
$voice.Speak($ready)
$readyAt = Get-Date
Write-Event 'READY: start run_probe.ps1 only after the author has formed the first pose and said so' $readyAt

function Get-EndRecord($path) {
    # Reads the last 8 KB without locking the probe out of its own file.
    $fs = [IO.File]::Open($path, 'Open', 'Read', 'ReadWrite')
    try {
        $n = [Math]::Min(8192, $fs.Length)
        [void]$fs.Seek(-$n, 'End')
        $buf = New-Object byte[] $n
        [void]$fs.Read($buf, 0, $n)
        $tail = [Text.Encoding]::UTF8.GetString($buf)
        if ($tail -match '\{"end":"(\w+)"') { return $Matches[1] }
        return $null
    } finally { $fs.Dispose() }
}

$deadline = (Get-Date).AddSeconds($WaitSeconds)
$file = $null
while (-not $file -and (Get-Date) -lt $deadline) {
    $file = Get-ChildItem -Path $runs -Filter $pattern -ErrorAction SilentlyContinue |
            Where-Object { $before -notcontains $_.Name } | Select-Object -First 1
    if (-not $file) { Start-Sleep -Milliseconds 20 }
}
if (-not $file) { Write-Event "CUE SIDE: no run file appeared within $WaitSeconds s"; $voice.Speak('計測が始まりませんでした'); exit 1 }
$created = $file.CreationTime
Write-Event "run file created ($($file.Name))" $created
Write-Event 'run file detected'
if ($created -lt $readyAt) {
    # Started during the explanation: catching up would speak the missed cues back to back. Refuse it.
    Write-Event "REFUSED: the run file was created $([math]::Round(($readyAt - $created).TotalMilliseconds)) ms before the ready announcement; no cue is spoken and the take is not used"
    $voice.Speak('説明の途中で計測が始まりました。この記録は使いません。力を抜いてください。')
    $voice.Dispose()
    exit 3
}
$late = [math]::Max(0, ((Get-Date) - $created).TotalMilliseconds)
$zero = [Diagnostics.Stopwatch]::StartNew()
$size, $grew, $check = -1, 0, 0
$state = 'running'
try {
    foreach ($cue in $cues) {
        while ($zero.ElapsedMilliseconds + $late -lt $cue[0]) {
            Start-Sleep -Milliseconds 10
            if ($zero.ElapsedMilliseconds - $check -lt 200) { continue }
            $check = $zero.ElapsedMilliseconds
            $result = Get-EndRecord $file.FullName
            $now = (Get-Item -LiteralPath $file.FullName).Length
            if ($now -ne $size) { $size, $grew = $now, $check }
            # A complete end record just before the last cue is the normal end: say the last cue now.
            if ($result -eq 'complete' -and $cue[0] -eq $cues[-1][0]) { break }
            if ($result -or $check - $grew -gt 1500) {
                $voice.SpeakAsyncCancelAll()
                $why = if ($result) { "end record '$result'" } else { 'file stopped growing for 1.5 s' }
                Write-Event "PROBE SIDE STOPPED before the $($cue[0]) ms cue: $why"
                $voice.Speak('計測が止まりました。力を抜いてください。')
                $state = 'probe stopped'
                exit 2
            }
        }
        $voice.SpeakAsyncCancelAll()
        [void]$voice.SpeakAsync($cue[1])
        Write-Event "cue $($cue[0]) ms: $($cue[1])"
    }
    Start-Sleep -Seconds 3
    $state = 'complete'
} finally {
    if ($state -eq 'running') { Write-Event 'CUE SIDE STOPPED: cue_voice was interrupted before its last cue; the probe is not stopped by this' }
    $voice.Dispose()
}
