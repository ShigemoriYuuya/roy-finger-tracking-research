# PINKY_WIP Alpha 0.2A: two real screen processes on one isolated settings folder (dev check, no driver, no live data).
"""Starts screen A, then screen B on the same temporary settings file, both on the TEST channel only (no driver runs,
so both show "not connected"). A picks a personal adjustment for the left ring, then closes; B closes last.
Prints the file after each step: the personal keys, left ring base and cleanExit.

    python -B alpha_dual_launch_check.py            -> source screens (python)
    python -B alpha_dual_launch_check.py <exe>      -> the frozen RoyPinkyAlpha.exe (launch with --test-root only)

Without single-instance protection B keeps the state it read at its start and its final save drops A's update.
"""
import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILE = "alpha_settings.json"
A_UPDATE_S, A_CLOSE_S, B_CLOSE_S = 2.5, 4.5, 7.0


def personal_profile():
    from alpha_selftest import test_profile
    return test_profile()


def child(role, folder):
    """One screen. Role A updates the left ring at A_UPDATE_S and closes at A_CLOSE_S; role B closes at B_CLOSE_S."""
    sys.path.insert(0, str(HERE))
    import alpha_gui

    def script(app):
        s = app.session
        if role == "A":
            def update():
                with s.lock:
                    s.results["left", "ring"] = {"ok": True, "cycles": 3, "used": 3, "profile": personal_profile(),
                                                 "text": "test"}
                s.choose("left", "ring", "update")
            app.root.after(int(A_UPDATE_S * 1000), update)
            app.root.after(int(A_CLOSE_S * 1000), app.close)
        else:
            app.root.after(int(B_CLOSE_S * 1000), app.close)

    if hasattr(alpha_gui, "single_instance"):
        return alpha_gui.main(["--test-root", folder], on_start=script)
    # code before the single-instance fix: the same screen and session, pointed at the test channel and folder
    import ctypes
    import tkinter as tk
    import alpha_calib as AC
    import alpha_ipc
    import alpha_settings as AS
    import assist_calib as C
    from alpha_session import Session
    alpha_ipc._NAME = r"Local\RoyPinkyAlphaTest01"
    ticks = ctypes.windll.kernel32.GetTickCount64
    ticks.restype = ctypes.c_ulonglong
    session = Session(clock=C.SourceClock(ticks), settings=AS.Settings(Path(folder) / FILE),
                      standard=AC.load_standard(), factory=alpha_ipc.Client)
    root = tk.Tk()
    app = alpha_gui.App(root, session)
    script(app)
    root.mainloop()
    return 0


def snapshot(path, label):
    try:
        s = json.loads(path.read_text(encoding="utf8"))
        text = (f"personal {sorted(s['personal'])}  left|ring base {s['fingers']['left|ring']['base']}  "
                f"cleanExit {s['cleanExit']}")
    except FileNotFoundError:
        text = "no file"
    line = f"{label:<34} {text}"
    print(line, flush=True)
    return line


def main(argv):
    exe = argv[0] if argv else None
    with tempfile.TemporaryDirectory(prefix="alpha_dual_") as folder:
        path = Path(folder) / FILE

        def start(role):
            if exe:
                # the frozen screen cannot run the scripted update; only the launch itself is checked there
                return subprocess.Popen([exe, "--test-root", folder])
            return subprocess.Popen([sys.executable, "-B", __file__, "--child", role, folder])

        print("source" if not exe else "frozen exe", flush=True)
        a = start("A")
        for _ in range(100):
            if path.exists():
                break
            time.sleep(.05)
        t0 = time.monotonic()
        snapshot(path, "A started")
        before = path.read_bytes()
        b = start("B")
        time.sleep(1.5)
        snapshot(path, f"B started (B exit {b.poll()})")
        if b.poll() is not None:
            print(f"B exited before any change by A; file bytes unchanged {path.read_bytes() == before}", flush=True)
        if exe:
            b.wait(10)
            print(f"B exit code {b.returncode}, file unchanged {path.read_bytes() == before}", flush=True)
            a.terminate()
            a.wait(10)
            return 0
        time.sleep(max(0., A_UPDATE_S + .8 - (time.monotonic() - t0)))
        snapshot(path, "A chose update (saved)")
        a.wait(15)
        snapshot(path, f"A closed (exit {a.returncode})")
        b.wait(15)
        snapshot(path, f"B closed (exit {b.returncode})")
    return 0


if __name__ == "__main__":
    if len(sys.argv) == 4 and sys.argv[1] == "--child":
        sys.exit(child(sys.argv[2], sys.argv[3]))
    sys.exit(main(sys.argv[1:]))
