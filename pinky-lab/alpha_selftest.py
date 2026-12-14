"""PINKY_WIP Alpha 0.2: headless self-test of the frozen app on the TEST channel only (Local\\RoyPinkyAlphaTest01).

    RoyPinkyAlpha.exe --selftest <result file>     (with alpha_test.exe pose ... running on the same PC)

Uses a temporary settings folder and the bundled standard reference, never the live channel or the user's settings:
start -> no calibration -> check each finger -> non-zero driver response -> uncheck -> zero -> global OFF.
Then (0.2A) the left ring personal adjustment through restarts: update -> output -> close -> restart (kept, chosen)
-> back to standard -> Esc -> close -> restart (kept, standard) -> switch back without measuring.
"""
import json
import ctypes
import tempfile
import time
from pathlib import Path

import alpha_calib as AC
import alpha_ipc
import alpha_settings as AS
import assist_calib as C
from alpha_session import Session, PAIRS

TEST_CHANNEL = r"Local\RoyPinkyAlphaTest01"


def run(out, seconds=8.):
    alpha_ipc._NAME = TEST_CHANNEL
    ticks = ctypes.windll.kernel32.GetTickCount64
    ticks.restype = ctypes.c_ulonglong
    standard = AC.load_standard()
    out(f"standard {sorted(standard)} version {next(iter(standard.values()))['version'] if standard else None}")
    if set(standard) != set(PAIRS):
        return False
    with tempfile.TemporaryDirectory() as folder:
        session = Session(clock=C.SourceClock(ticks), settings=AS.Settings(Path(folder) / AS.FILE_NAME),
                          standard=standard, factory=alpha_ipc.Client)
        end = time.monotonic() + seconds

        def wait(cond, what):
            while time.monotonic() < end:
                time.sleep(.02)
                state = session.tick()
                if cond(state):
                    return state
            out(f"timeout: {what}")
            raise TimeoutError(what)

        def answered(_):
            return len(session.frames) == 2 and all(
                f["revision"] == (session.revision if session.command() else 0) for f in session.frames.values())

        def delta(key):
            return session.frames[key[0]]["delta"][key[1]]

        try:
            wait(lambda s: len(s["hands"]) == 2, "input of both hands")
            out("input: both hands, every finger off")
            for key in PAIRS:
                session.set_selected(*key, True)
                state = wait(lambda s: answered(s) and s["rows"][key]["status"] == "active", f"{key} on")
                others = [delta(k) for k in PAIRS if k != key]
                out(f"{key[0]} {key[1]}: checked -> {state['rows'][key]['text']}, others {max(others):.3f}")
                if delta(key) <= 1. or any(others):
                    return False
                session.set_selected(*key, False)
                wait(lambda s: answered(s) and not any(delta(k) for k in PAIRS), f"{key} off")
                out(f"{key[0]} {key[1]}: unchecked -> 0")
            for key in PAIRS:
                session.set_selected(*key, True)
            wait(lambda s: answered(s) and all(delta(k) > 1. for k in PAIRS), "all on")
            session.all_off()
            state = wait(lambda s: answered(s) and not any(delta(k) for k in PAIRS), "global off")
            out("global OFF -> all 0, unchecked " + str(not any(r["selected"] for r in state["rows"].values())))
            return not any(r["selected"] for r in state["rows"].values())
        except TimeoutError:
            return False
        finally:
            session.close()


def test_profile(hand="left", finger="ring", scale=.6):
    """A personal adjustment for tests: the standard of that finger with a smaller range (no measurement)."""
    std = AC.load_standard()[hand, finger]
    prof = {k: dict(std[k]) for k in ("o", "u", "C", "sigma")}
    prof["C"] = {j: round(scale * c, 3) for j, c in prof["C"].items()}
    prof.update(method=AC.METHOD, standard=std["version"], model=AC.MODEL[hand], type="frame_controller",
                hand=hand, finger=finger, range="1")
    return prof


def persist(out, seconds=8.):
    alpha_ipc._NAME = TEST_CHANNEL
    ticks = ctypes.windll.kernel32.GetTickCount64
    ticks.restype = ctypes.c_ulonglong
    standard, key = AC.load_standard(), ("left", "ring")
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / AS.FILE_NAME

        def start():
            s = Session(clock=C.SourceClock(ticks), settings=AS.Settings(path), standard=standard,
                        factory=alpha_ipc.Client)
            wait(s, lambda st: len(st["hands"]) == 2, "input of both hands")
            return s

        def wait(s, cond, what):
            end = time.monotonic() + seconds
            while time.monotonic() < end:
                time.sleep(.02)
                state = s.tick()
                if cond(state):
                    return state
            out(f"timeout: {what}")
            raise TimeoutError(what)

        def stage(label):
            d = json.loads(path.read_text(encoding="utf8"))
            f = d["fingers"]["left|ring"]
            row = (sorted(d["personal"]), f["base"], d["cleanExit"], f["selected"])
            out(f"{label:<26} personal {row[0]}  base {row[1]:<8} cleanExit {row[2]!s:<5} selected {row[3]}")
            return row

        prof = test_profile()
        s = start()
        with s.lock:
            s.results[key] = {"ok": True, "cycles": 3, "used": 3, "profile": prof, "text": "selftest"}
        s.choose(*key, "update")
        ok = stage("update (saved at once)") == (["left|ring"], "personal", False, False)
        s.set_selected(*key, True)
        st = wait(s, lambda x: x["rows"][key]["status"] == "active" and s.frames["left"]["delta"]["ring"] > 0,
                  "personal output")
        ok &= s.command()[key]["profile"]["C"] == prof["C"]
        out(f"left ring personal output -> {st['rows'][key]['text']}")
        s.close()
        ok &= stage("close") == (["left|ring"], "personal", True, True)
        s = start()
        ok &= s.base_of(*key)[0] == "personal" and s.control(*key)["selected"]
        ok &= stage("restart") == (["left|ring"], "personal", False, True)
        wait(s, lambda x: x["rows"][key]["status"] == "active", "restored output")
        s.set_base(*key, "standard")
        s.all_off()
        ok &= stage("standard, Esc") == (["left|ring"], "standard", False, False)
        s.close()
        ok &= stage("close") == (["left|ring"], "standard", True, False)
        s = start()
        has = s.tick()["rows"][key]["has_personal"]
        s.set_base(*key, "personal")
        ok &= has and s.base_of(*key)[0] == "personal"
        out(f"restart: base standard with personal kept {has}; switched back without measuring "
            f"{s.base_of(*key)[0] == 'personal'}")
        s.close()
        ok &= stage("close") == (["left|ring"], "personal", True, False)
        return bool(ok)


def main(path):
    lines = []
    try:
        ok = run(lines.append)
        try:
            ok = persist(lines.append) and ok
        except TimeoutError:
            ok = False
    except Exception as e:                         # report, never crash silently in a windowed exe
        lines.append(f"error {e.__class__.__name__}: {e}")
        ok = False
    lines.append("PASS" if ok else "FAIL")
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf8")
    return 0 if ok else 1
