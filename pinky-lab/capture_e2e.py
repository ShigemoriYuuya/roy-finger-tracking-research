"""PINKY_WIP 02J (REVIEW_OPUS_5_5_02I 2.3): isolated end-to-end check of the real `cue_voice.ps1 calib` branch.

For each case it starts the real PowerShell script with an isolated runs folder (-Runs) and the voice written to
a WAV file (-AudioOut), waits for READY in the new per-run cue log, then a fake probe writes a synthetic record
take in the probe's format in real time, named record_<hand>_3_<GetTickCount64 start>.jsonl like the probe.
Finally assist_capture analyses the pair. Nothing touches the real runs folder, the probe, the driver, SteamVR or
any setting; nothing is played on the speakers.

Usage:  python -B capture_e2e.py <empty work folder> [--out <report.txt>] [--cases a,b,...]
        python -B capture_e2e.py durations [--out <file>]       (spoken length of each calib sentence)
        python -B capture_e2e.py mockcases <empty folder> [--out <file>]   (record / cue cases of REVIEW 2.2, 2.3,
                                                                           written at once, no PowerShell)
        python -B capture_e2e.py edges [--out <file>]           (the existing record takes on the driver.ms window)"""
import ctypes
import re
import subprocess
import sys
import threading
import time
from pathlib import Path

import assist_capture as CP

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "cue_voice.ps1"
_tick = ctypes.windll.kernel32.GetTickCount64
_tick.restype = ctypes.c_ulonglong


def tick64():
    return int(_tick())


def fake_probe(runs, hand, start=None, abort_at=None, extra_at=None, **body):
    """Write one synthetic record take in real time. Returns its path."""
    header, rows, tail = CP.mock_body(hand=hand, **body)       # built first: the probe creates its file at once
    start = tick64() if start is None else start
    path = Path(runs) / f"record_{hand}_3_{start}.jsonl"
    if path.resolve().parent == (HERE / "runs").resolve():
        raise SystemExit("refused: never write into the real runs folder")
    with open(path, "w", encoding="utf8", newline="\n") as fh:
        fh.write(CP.dumps(header) + "\n")
        fh.flush()
        i, extra_done = 0, False
        while i < len(rows):
            now = tick64() - start
            while i < len(rows) and rows[i]["t"] <= now:
                if abort_at is not None and rows[i]["t"] >= abort_at:
                    got = {r: [x[f"driver{r}"] for x in rows[:i] if x.get(f"driver{r}")] for r in CP.RANGES}
                    ranges = {r: dict(tail["ranges"][r], frames=len(g), serial=g[-1]["serial"] if g else 0)
                              for r, g in got.items()}
                    tail = dict(tail, end="aborted", t=now, rows=i, reason="synthetic stop", ranges=ranges)
                    fh.write(CP.dumps(tail) + "\n")
                    return path
                fh.write(CP.dumps(rows[i]) + "\n")
                i += 1
            fh.flush()
            if extra_at is not None and now >= extra_at and not extra_done:
                (Path(runs) / f"record_{hand}_3_{start + 7}.jsonl").write_text(CP.dumps(header) + "\n")
                extra_done = True
            time.sleep(.01)
        while tick64() - start < CP.RECORD_MS:
            time.sleep(.005)
        fh.write(CP.dumps(tail) + "\n")
    return path


def wait_line(log, prefix, timeout=120):
    t0 = time.time()
    while time.time() - t0 < timeout:
        if log.is_file():
            try:
                text = log.read_text(encoding="utf-8-sig")
            except OSError:
                text = ""
            for line in text.splitlines():
                m = CP.LINE.match(line.strip())
                if m and m.group(3).startswith(prefix):
                    return int(m.group(2))
        time.sleep(.05)
    return None


CASES = {
    "normal_left": dict(hand="left"),
    "normal_right": dict(hand="right"),
    "started_during_explanation": dict(hand="left", early=True),
    "other_hand_file": dict(hand="left", probe_hand="right"),
    "mixed_records": dict(hand="left", extra_at=6000),
    "probe_stopped": dict(hand="left", abort_at=12000),
}


def run_case(work, name, spec, out):
    d = Path(work) / name
    runs = d / "runs"
    runs.mkdir(parents=True)
    log, wav = d / "cue.log", d / "voice.wav"
    hand = spec["hand"]
    with open(d / "console.txt", "w", encoding="utf8") as con:
        ps = subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(SCRIPT), "calib",
                               hand, "-Log", str(log), "-Runs", str(runs), "-AudioOut", str(wav), "-WaitSeconds", "60"],
                              stdout=con, stderr=subprocess.STDOUT)
        begin = wait_line(log, "CALIB BEGIN")
        ready = wait_line(log, "READY")
        take = None
        if ready is None:
            out[name] = {"error": "no READY"}
        else:
            kw = {k: spec[k] for k in ("abort_at", "extra_at") if k in spec}
            if spec.get("early"):
                # a probe started during the explanation: its start tick is before READY
                kw["start"] = begin + (1 << 32) * (tick64() >> 32) if begin is not None else None
            take = fake_probe(runs, spec.get("probe_hand", hand), **kw)
        try:
            code = ps.wait(timeout=90)
        except subprocess.TimeoutExpired:
            ps.kill()
            code = "timeout"
    res = CP.analyze_take(take, cue_log=log) if take else None
    out[name] = {"exit": code, "take": take.name if take else None, "res": res, "log": log}


MOCK_CASES = {
    "左 正常": dict(hand="left"), "右 正常": dict(hand="right"),
    "R0 が最初から最後までない": dict(missing_range="0"), "R1 が最初から最後までない": dict(missing_range="1"),
    "小指だけ不正（骨が null）": dict(bad_finger="pinky"), "途中で中断（12 秒、aborted）": dict(cut_ms=12000, end="aborted"),
    "15 秒で complete": dict(cut_ms=15000), "driver.ms の逆行": dict(reverse_at=9000), "同じ serial の重複": dict(dup_at=9000),
    "非有限値（小指、8.0-8.3 秒）": dict(nan=("pinky", 8000, 8300)), "applied 混入（R1 = 1）": dict(applied=(8000, 8100, 1, "1")),
    "applied 不明（R0）": dict(applied=(8000, 8100, None, "0")), "lapses（R0）": dict(lapse_at=9000),
    "動きが 6 秒遅れ（窓は固定）": dict(delay=6000),
    "合図: 開始が 400 ms 早い": dict(cue={"late": {"start": -400}}), "合図: 終了が 350 ms 遅い": dict(cue={"late": {"stop": 350}}),
    "合図: 開始の欠落": dict(cue={"drop": ("start",)}), "合図: 終了の重複": dict(cue={"dup": ("stop",)}),
    "合図: 説明中に計測開始": dict(cue={"ready_after": 100}), "合図: 別の手": dict(cue={"begin_hand": "right"}),
    "合図: 途中停止": dict(cue={"extra": ((15000, "PROBE SIDE STOPPED before the 20000 ms cue: end record 'aborted'"),),
                              "end_line": False}),
}


def mock_cases(argv):
    work = Path(argv[0])
    if work.exists() and any(work.iterdir()):
        raise SystemExit("refused: the work folder must be new or empty")
    opts = dict(zip(argv[1::2], argv[2::2]))
    lines = ["Synthetic mock takes in the probe's record format (not real takes). The window is driver.ms [4500, 14500)."]
    for i, (name, kw) in enumerate(MOCK_CASES.items()):
        kw = dict(kw)
        hand = kw.pop("hand", "left")
        p, c = CP.mock_take(work / f"case{i:02d}", hand=hand, start=5000000 + 100000 * i, **kw)
        res = CP.analyze_take(p, cue_log=c)
        lines.append(f"\n## {name}")
        CP.report(res, out=lambda s: lines.append("  " + s))
        lines.append(f"  4 keys: {len(res['results'])}; record {res['record_ok']}; cue {res['cue_ok']}; complete4 "
                     f"{res['complete4']}; partial {res['partial']}")
    text = "\n".join(lines) + "\n"
    print(text)
    if "--out" in opts:
        Path(opts["--out"]).write_text(text, encoding="utf8")
    return 0


def edges(argv):
    opts = dict(zip(argv[::2], argv[1::2]))
    lines = ["Existing record takes (02F, read only) on the 02J window: driver.ms [4500, 14500) per Range; row t shown for"
             " audit. They have no calib cue log, so none is a calibration observation."]
    for n in ("record_left_3_50233093", "record_left_3_50292281", "record_right_3_50359859", "record_right_3_50414062"):
        p = HERE / "runs" / f"{n}.jsonl"
        if not p.is_file():
            lines.append(f"\n{n}: not present")
            continue
        res = CP.analyze_take(p)
        lines.append("")
        CP.report(res, out=lines.append)
    text = "\n".join(lines) + "\n"
    print(text)
    if "--out" in opts:
        Path(opts["--out"]).write_text(text, encoding="utf8")
    return 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if argv and argv[0] == "durations":
        return durations(argv[1:])
    if argv and argv[0] == "mockcases":
        return mock_cases(argv[1:])
    if argv and argv[0] == "edges":
        return edges(argv[1:])
    if not argv:
        raise SystemExit(__doc__)
    work = Path(argv[0])
    if work.exists() and any(work.iterdir()):
        raise SystemExit("refused: the work folder must be new or empty")
    work.mkdir(parents=True, exist_ok=True)
    opts = dict(zip(argv[1::2], argv[2::2]))
    names = opts.get("--cases", ",".join(CASES)).split(",")
    out, threads = {}, []
    for n in names:
        th = threading.Thread(target=run_case, args=(work, n, CASES[n], out))
        th.start()
        threads.append(th)
        time.sleep(.3)
    for th in threads:
        th.join()
    lines = []
    for n in names:
        o = out[n]
        lines.append(f"## {n}  (cue_voice exit {o.get('exit')})")
        events = [CP.LINE.match(x.strip()).group(3) for x in o["log"].read_text(encoding="utf-8-sig").splitlines()
                  if CP.LINE.match(x.strip())]
        lines += ["  log: " + re.sub(r"\(record_\w+?_3_\d+\.jsonl\)", "(<take>)", e) for e in events]
        if o.get("res"):
            CP.report(o["res"], out=lambda s: lines.append("  " + s))
        lines.append("")
    if "normal_left" in out and out["normal_left"].get("res"):
        lines += mutations(work, out["normal_left"])
    text = "\n".join(lines)
    print(text)
    if "--out" in opts:
        Path(opts["--out"]).write_text(text, encoding="utf8")
    return 0


def mutations(work, case):
    """The normal left cue log with one cue missing, doubled, 400 ms early or 400 ms late, or with a READY after
    the start (each a copy; the take is the same file)."""
    src = case["log"].read_text(encoding="utf-8-sig").splitlines()
    take = Path(work) / "normal_left" / "runs" / case["take"]
    start = int(CP.NAME.match(case["take"]).group(2))

    def shift(line, ms):
        m = CP.LINE.match(line)
        return f"{m.group(1)} tick={(int(m.group(2)) + ms) % CP.WRAP} {m.group(3)}"

    idx = {n: next(i for i, x in enumerate(src) if f"cue {ms} ms request" in x) for ms, n in CP.CUES}
    ready = next(i for i, x in enumerate(src) if " READY" in x)
    variants = {
        "start cue missing": [x for i, x in enumerate(src) if i != idx["start"]],
        "stop cue doubled": src[:idx["stop"] + 1] + [src[idx["stop"]]] + src[idx["stop"] + 1:],
        "start cue 400 ms early": [shift(x, -400) if i == idx["start"] else x for i, x in enumerate(src)],
        "stop cue 400 ms late": [shift(x, 400) if i == idx["stop"] else x for i, x in enumerate(src)],
        "stop cue 250 ms late (inside the tolerance)": [shift(x, 250) if i == idx["stop"] else x
                                                        for i, x in enumerate(src)],
        "READY after the probe start": [shift(x, start + 50 - int(CP.LINE.match(x).group(2)))
                                        if i == ready else x for i, x in enumerate(src)],
        "END complete missing": [x for x in src if "END complete" not in x],
        "line of another cue mode": src[:3] + ["2026-12-13T10:00:00.000 cue 4000 ms: 強く握って"] + src[3:],
    }
    out = ["## cue log variants of normal_left (copies; the take is unchanged)"]
    for name, lines in variants.items():
        p = Path(work) / f"variant_{len(out)}.log"
        p.write_text("\n".join(lines) + "\n", encoding="utf8")
        ok, facts, reasons = CP.read_cue_log(p, take.name, "left")
        out.append(f"  {name}: {'ok' if ok else 'NG'}" + ("" if ok else "  " + " / ".join(reasons)))
    return out + [""]


DUR_PS = r"""
Add-Type -AssemblyName System.Speech
$v = New-Object System.Speech.Synthesis.SpeechSynthesizer
try { $v.SelectVoiceByHints([System.Speech.Synthesis.VoiceGender]::Female, [System.Speech.Synthesis.VoiceAge]::Adult, 0, [Globalization.CultureInfo]'ja-JP') } catch {}
$v.Rate = 1
$i = 0
foreach ($s in [IO.File]::ReadAllLines($args[0], [Text.Encoding]::UTF8)) {
    $v.SetOutputToWaveFile((Join-Path $args[1] ("s{0}.wav" -f $i))); $v.Speak($s); $v.SetOutputToNull(); $i++
}
$v.Voice.Name
$v.Dispose()
"""


def audible(path, level=800):
    """(file length, end of the audible part) in ms of one 16-bit PCM WAV (the synthesizer adds trailing silence)."""
    import struct
    import wave
    with wave.open(str(path)) as w:
        n, fr, ch = w.getnframes(), w.getframerate(), w.getnchannels()
        s = struct.unpack(f"<{n * ch}h", w.readframes(n))
    loud = [k for k, v in enumerate(s) if abs(v) > level]
    return n * 1000 // fr, (loud[-1] // ch) * 1000 // fr if loud else 0


def calib_texts(hand="left"):
    """The calib branch's cue and explanation sentences, read from the script text (the script is the source)."""
    text = SCRIPT.read_text(encoding="utf-8-sig")
    side = "右手" if hand == "right" else "左手"
    cue = re.search(r"\$cueC = @\((.*?)\)\r?\n    \$explainC", text, re.S).group(1)
    cues = [(int(ms), s.replace("$side", side)) for ms, s in re.findall(r"@\((\d+), [\"'](.*?)[\"']\)", cue)]
    exp = re.search(r"\$explainC = @\((.*?)\)\r?\n", text, re.S).group(1)
    expl = [s.replace("$($side)", side) for s in re.findall(r"[\"'](.*?)[\"']", exp)]
    ready = re.search(r"\$readyC = '(.*?)'", text).group(1)
    return cues, expl, ready


def durations(argv):
    import tempfile
    opts = dict(zip(argv[::2], argv[1::2]))
    lines = []
    for hand in ("left", "right"):
        cues, expl, ready = calib_texts(hand)
        sentences = [s for _, s in cues] + expl + [ready]
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "s.txt"
            src.write_text("\n".join(sentences), encoding="utf8")
            ps = Path(tmp) / "d.ps1"
            ps.write_text(DUR_PS, encoding="utf-8-sig")
            voice = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(ps),
                                    str(src), tmp], capture_output=True, text=True, encoding="utf8").stdout.strip()
            ms = [audible(Path(tmp) / f"s{i}.wav") for i in range(len(sentences))]
        lines.append(f"## {hand}  voice {voice}, rate 1  (file = WAV length with trailing silence; audible = last "
                     f"sample above 800 / 32767)")
        for i, (at, s) in enumerate(cues):
            room = cues[i + 1][0] - at if i + 1 < len(cues) else None
            lines.append(f"  cue {at:>5} ms  file {ms[i][0]:>5} ms  audible until {ms[i][1]:>5} ms  "
                         + (f"next cue after {room:>5} ms  {'ok' if ms[i][1] < room else 'CUT'}" if room else
                            "last cue (the probe ends at 30 s)") + f"  {s}")
        for j, s in enumerate(expl + [ready]):
            lines.append(f"  explanation  audible until {ms[len(cues) + j][1]:>5} ms  {s}")
    text = "\n".join(lines)
    print(text)
    if "--out" in opts:
        Path(opts["--out"]).write_text(text + "\n", encoding="utf8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
