"""PINKY_WIP: prepare a disposable x64 lab under out/. Never installs or launches SteamVR."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import urllib.request

ROOT = Path(__file__).resolve().parent
REPO = ROOT.parent
OUT = ROOT / "out"
SRC = OUT / "source"
BUILD = OUT / "build"
SDK = OUT / "sdk"
MINHOOK = "c3fcafdc10146beb5919319d0683e44e3c30d537"
FILES = {
    "headers/openvr.h": "0c217387163b6e2b7712a9bb650085f4dc8546041270bb3e2d726901a025dc93",
    "lib/win64/openvr_api.lib": "a0bf57c5920f569e8d21ab3e5bc95bac4b73e2016217f8b5b93495a2a7197bbb",
    "bin/win64/openvr_api.dll": "e61701f75930b4c47615d17f5901ca62edf1a948f5ea804d4cbbdc94ad2e6e2e",
    "LICENSE": "f56ff606104d4ef18e617921a75c73ad73b5a1a1d70c69590c29de16919e04ad",
}


def git(*args, cwd=REPO):
    return subprocess.check_output(["git", *args], cwd=cwd)


def export():
    for name in ("driver/CMakeLists.txt", "driver/src/driver_finger_smoother.cpp",
                 "driver/resources/driver.vrdrivermanifest", "shared/shared_config.hpp"):
        dest = SRC / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(REPO / name, dest)
    cpp = SRC / "driver/src/driver_finger_smoother.cpp"
    s = cpp.read_text(encoding="utf8")

    def replace(old, new):
        nonlocal s
        if s.count(old) != 1:
            raise ValueError("Expected a unique insertion point: " + old)
        s = s.replace(old, new)

    replace("namespace {", '#include "driver.hpp" // PINKY_WIP\n\nnamespace {')
    replace("struct SkeletonStreamState {", """struct SkeletonStreamState {
    lab::Trial trial{}; // PINKY_WIP""")
    replace("uint32_t roleRetryCount = 0;", """int labHand = -1; // PINKY_WIP
    uint32_t roleRetryCount = 0;""")
    replace("g_HandleInfo[*pHandle] = HandleInfo{side, ulContainer};", """// PINKY_WIP
            auto& info = g_HandleInfo[*pHandle];
            info = HandleInfo{side, ulContainer};
            info.labHand = lab::explicitHand(pchSkeletonPath);
            lab::grip(info.labHand, pGripLimitTransforms, unGripLimitTransformCount, LogMsg);""")
    tail = "    }\n\n    return origFn(thisPtr, ulComponent, eMotionRange, smoothed.data(), unTransformCount);"
    replace(tail, """        // PINKY_WIP: reject guessed or ambiguous hands. Use the existing locked scope.
        int hand = it->second.labHand;
        if (hand >= 0 && lab::link && it->second.container != vr::k_ulInvalidPropertyContainer &&
            side == (hand == 0 ? HandSide::Left : HandSide::Right)) {
            bool unique = true;
            for (const auto& item : g_HandleInfo)
                if (item.first != ulComponent && item.second.labHand == hand) unique = false;
            if (unique) stream.trial.sample(lab::link, GetTickCount64(), ulComponent, hand,
                static_cast<unsigned>(eMotionRange), pTransforms, smoothed.data());
        }
""" + tail)
    # No V1 initialization or status writes. Respect the persisted master switch only.
    replace("""void InitSettings() { InitSharedMemory(); }
void PollSettings() { PollSharedMemory(); }
void CleanupSettings() { CleanupSharedMemory(); }""", """// PINKY_WIP: read only, no live GUI connection.
void InitSettings() {
    g_ActiveConfig = MakeDefaultPayload();
    try {
        if (!LoadPayloadFromJson(g_ActiveConfig)) g_ActiveConfig.masterEnabled = 0;
    } catch (...) { g_ActiveConfig.masterEnabled = 0; }
    lab::start();
}
void PollSettings() {}
void CleanupSettings() { lab::stop(); }""")
    cpp.write_text(s, encoding="utf8")
    with (SRC / "driver/CMakeLists.txt").open("a", encoding="utf8") as cm:
        cm.write("""
# PINKY_WIP: build only the disposable test targets
target_include_directories(driver_roy_finger_smoother PRIVATE "${LAB}/probe")
add_executable(pinky_probe "${LAB}/probe/probe.cpp")
add_executable(channel_test "${LAB}/probe/channel_test.cpp")
add_executable(layout_test "${LAB}/contract/layout.cpp")
add_executable(format_test "${LAB}/probe/format_test.cpp")
foreach(t pinky_probe channel_test format_test)
    target_include_directories(${t} PRIVATE "${LAB}/out/sdk")
    target_compile_options(${t} PRIVATE /utf-8 /W4)
endforeach()
target_link_libraries(pinky_probe PRIVATE "${LAB}/out/sdk/openvr_api.lib")
target_link_libraries(format_test PRIVATE "${LAB}/out/sdk/openvr_api.lib")
""")


def dependencies():
    SDK.mkdir(parents=True, exist_ok=True)
    for path, expected in FILES.items():
        target = SDK / Path(path).name
        if not target.exists():
            url = "https://raw.githubusercontent.com/ValveSoftware/openvr/v2.12.14/" + path
            with urllib.request.urlopen(url, timeout=40) as r:
                content = r.read()
            if hashlib.sha256(content).hexdigest() != expected:
                raise ValueError(path)
            target.write_bytes(content)
        if hashlib.sha256(target.read_bytes()).hexdigest() != expected:
            raise ValueError(target)
    # Use the two independently SHA-checked Baseline headers and the pinned MinHook if cached.
    cache = REPO / "driver/build"
    for path in ("openvr_driver.h", "nlohmann/json.hpp"):
        file = cache / "third_party/include" / path
        if file.is_file():
            dest = BUILD / "third_party/include" / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(file, dest)
    hook = cache / "_src/minhook"
    if (hook / ".git").exists() and git("rev-parse", "HEAD", cwd=hook).decode().strip() == MINHOOK:
        for path in git("ls-tree", "-r", "--name-only", MINHOOK, cwd=hook).decode().splitlines():
            dest = SRC / "minhook" / path
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(git("show", f"{MINHOOK}:{path}", cwd=hook))
        return [f"-DFETCHCONTENT_SOURCE_DIR_MINHOOK={(SRC / 'minhook').as_posix()}"]
    return []


def main():
    if os.name != "nt" or not OUT.resolve().is_relative_to(ROOT):
        raise RuntimeError("Build in a local Windows copy of pinky-lab.")
    export()
    options = dependencies()
    vswhere = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
    path = subprocess.check_output([vswhere, "-latest", "-products", "*", "-find",
                                    r"Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe"])
    cmake = path.decode().strip() or "cmake"
    subprocess.run([cmake, "-S", SRC / "driver", "-B", BUILD, "-G", "Visual Studio 17 2022",
                    "-A", "x64", f"-DLAB={ROOT.as_posix()}", *options], check=True)
    subprocess.run([cmake, "--build", BUILD, "--config", "Release"], check=True)
    exe = BUILD / "Release"
    shutil.copyfile(SDK / "openvr_api.dll", exe / "openvr_api.dll")
    shutil.copyfile(SDK / "LICENSE", exe / "OpenVR-LICENSE.txt")
    shutil.copyfile(ROOT / "probe/actions.json", exe / "actions.json")
    for controller in ("roy", "knuckles"):
        binding = {"controller_type": controller, "name": "Pinky Lab", "description": "Skeletal input",
                   "bindings": {"/actions/lab": {"skeleton": [
                       {"output": f"/actions/lab/in/{side}", "path": f"/user/hand/{side}/input/skeleton/{side}"}
                       for side in ("left", "right")]}}}
        (exe / f"binding_{controller}.json").write_text(json.dumps(binding, indent=2), encoding="utf8")
    subprocess.run([exe / "channel_test.exe"], cwd=exe, check=True)
    # PINKY_WIP R4: sample written by the probe's own writers; test_analysis.py parses it.
    subprocess.run([exe / "format_test.exe", OUT / "format_sample.jsonl"], cwd=exe, check=True)
    layout = OUT / "layout.txt"
    layout.write_bytes(subprocess.check_output([exe / "layout_test.exe"]))
    env = dict(os.environ, DOTNET_CLI_HOME=str(OUT / "dotnet"), DOTNET_CLI_TELEMETRY_OPTOUT="1",
               DOTNET_GENERATE_ASPNET_CERTIFICATE="false", DOTNET_NOLOGO="1")
    subprocess.run(["dotnet", "build", ROOT / "contract/Layout.csproj", "-c", "Release",
                    "--artifacts-path", OUT / "contract", "-o", OUT / "layout"], env=env, check=True)
    subprocess.run(["dotnet", OUT / "layout/Layout.dll", layout], env=env, check=True)
    print("OK. No driver registered. See PHASE0.md before using the probe.")


if __name__ == "__main__":
    main()
