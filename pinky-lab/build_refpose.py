"""PINKY_WIP 02L1 (REVIEW_OPUS_5_5_02L 4.1): build the read-only reference pose reader and run its mock checks.

  python -B build_refpose.py

Builds pinky-lab/refpose into out/refpose_build with the pinned SDK already in out/sdk (SHA-256 checked, never
downloaded here). It does not touch out/build (the lab DLL and the probe are not rebuilt), never starts SteamVR,
never registers anything and never runs the reader with --live. It runs refpose_test.exe and refpose.exe --mock
for every scenario into out/refpose_mock/ (that folder is emptied first: only its own outputs are there).
"""
import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "out"
SDK = OUT / "sdk"
BUILD = OUT / "refpose_build"
MOCK = OUT / "refpose_mock"
PINNED = {"openvr.h": "0c217387163b6e2b7712a9bb650085f4dc8546041270bb3e2d726901a025dc93",
          "openvr_api.lib": "a0bf57c5920f569e8d21ab3e5bc95bac4b73e2016217f8b5b93495a2a7197bbb",
          "openvr_api.dll": "e61701f75930b4c47615d17f5901ca62edf1a948f5ea804d4cbbdc94ad2e6e2e",
          "LICENSE": "f56ff606104d4ef18e617921a75c73ad73b5a1a1d70c69590c29de16919e04ad"}
SCENARIOS = ("ok", "missing_fist", "nan_fist", "identical", "fist_equals_open", "wrong_hand", "switch", "bones30",
             "parent", "inactive", "model_mismatch")


def check_sdk():
    for name, want in PINNED.items():
        p = SDK / name
        if not p.is_file() or hashlib.sha256(p.read_bytes()).hexdigest() != want:
            raise RuntimeError(f"pinned SDK file missing or changed: out/sdk/{name} (run build.py first)")


def cmake():
    vswhere = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
    path = subprocess.check_output([vswhere, "-latest", "-products", "*", "-find",
                                    r"Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe"])
    return path.decode().strip() or "cmake"


def main():
    if os.name != "nt":
        raise RuntimeError("Windows only")
    check_sdk()
    cm = cmake()
    subprocess.run([cm, "-S", ROOT / "refpose", "-B", BUILD, "-G", "Visual Studio 17 2022", "-A", "x64",
                    f"-DSDK={SDK.as_posix()}"], check=True)
    subprocess.run([cm, "--build", BUILD, "--config", "Release"], check=True)
    exe = BUILD / "Release"
    shutil.copyfile(SDK / "openvr_api.dll", exe / "openvr_api.dll")
    shutil.copyfile(SDK / "LICENSE", exe / "OpenVR-LICENSE.txt")
    shutil.copyfile(ROOT / "refpose/refpose_actions.json", exe / "refpose_actions.json")
    for controller in ("roy", "knuckles"):
        binding = {"controller_type": controller, "name": "Pinky Reference Pose", "description": "Skeletal input",
                   "bindings": {"/actions/refpose": {"skeleton": [
                       {"output": f"/actions/refpose/in/{side}", "path": f"/user/hand/{side}/input/skeleton/{side}"}
                       for side in ("left", "right")]}}}
        (exe / f"binding_refpose_{controller}.json").write_text(json.dumps(binding, indent=2), encoding="utf8")
    subprocess.run([exe / "refpose_test.exe"], cwd=exe, check=True)
    if MOCK.exists():
        shutil.rmtree(MOCK)
    MOCK.mkdir(parents=True)
    for sc in SCENARIOS:
        r = subprocess.run([exe / "refpose.exe", "--mock", sc, "--side", "right", "--out", MOCK / f"{sc}.json"],
                           cwd=exe, capture_output=True, text=True, encoding="utf-8", errors="replace")
        print(sc, r.returncode, r.stdout.strip() or r.stderr.strip())
    r = subprocess.run([exe / "refpose.exe", "--mock", "ok", "--side", "right", "--out", MOCK / "dynamic_ok.json",
                        "--dynamic", "3"], cwd=exe, capture_output=True, text=True, encoding="utf-8", errors="replace")
    print("dynamic", r.returncode, r.stdout.strip())
    r = subprocess.run([exe / "refpose.exe", "--mock", "ok", "--side", "right", "--out", MOCK / "ok.json"],
                       cwd=exe, capture_output=True, text=True, encoding="utf-8", errors="replace")
    print("existing output refused:", r.returncode == 3)
    r = subprocess.run([exe / "refpose.exe"], cwd=exe, capture_output=True, text=True, encoding="utf-8", errors="replace")
    print("no arguments: usage, exit", r.returncode)
    return 0


if __name__ == "__main__":
    sys.exit(main())
