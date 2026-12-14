"""PINKY_WIP: isolated Baseline export. No registration or launch."""
import os
import shutil
import subprocess
from pathlib import Path
from build import ROOT, OUT, REPO

SRC, BUILD = OUT / "alpha_source", OUT / "alpha_build"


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
            raise ValueError(old)
        s = s.replace(old, new)

    replace("namespace {", '#include "driver.hpp" // PINKY_WIP\nnamespace {')
    replace("uint32_t roleRetryCount = 0;", """int hand = -1; // PINKY_WIP
    bool verified = false;
    uint32_t roleRetryCount = 0;""")
    replace("g_HandleInfo[*pHandle] = HandleInfo{side, ulContainer};", """// PINKY_WIP
            auto& entry=g_HandleInfo[*pHandle];
            if(entry.hand>=0) alpha::streams[entry.hand].reset();
            entry=HandleInfo{side,ulContainer};
            entry.hand=alpha::hand(pchSkeletonPath);
            if(entry.hand>=0) alpha::streams[entry.hand].reset();""")
    replace("auto now = std::chrono::steady_clock::now();\n\n    {\n        std::lock_guard<std::mutex> lock(g_StateMutex);",
            """alpha::Frame frame{}; int h=-1; // PINKY_WIP
    auto now = std::chrono::steady_clock::now();

    {
        std::lock_guard<std::mutex> lock(g_StateMutex);""")
    replace("""    }

    return origFn(thisPtr, ulComponent, eMotionRange, smoothed.data(), unTransformCount);""",
            """        // PINKY_WIP: bounded checks in Baseline's existing lock.
        h=it->second.hand;
        if(h>=0 && it->second.verified && alpha::unique(g_HandleInfo,ulComponent,h) &&
           side==(h?HandSide::Right:HandSide::Left)) {
            alpha::streams[h].sample(h,unsigned(eMotionRange),GetTickCount64(),
                                               pTransforms,smoothed.data(),frame);
        }
    }

    auto result=origFn(thisPtr,ulComponent,eMotionRange,smoothed.data(),unTransformCount);
    if(result==vr::VRInputError_None && frame.time) alpha::report(h,frame);
    return result;""")
    replace("""void InitSettings() { InitSharedMemory(); }
void PollSettings() { PollSharedMemory(); }
void CleanupSettings() { CleanupSharedMemory(); }""", """// PINKY_WIP: persisted settings only. No V1 access.
void ReadConfig() {
    auto cfg=MakeDefaultPayload();
    cfg.masterEnabled=0;
    try { if(!LoadPayloadFromJson(cfg)) cfg.masterEnabled=0; }
    catch(...) { cfg.masterEnabled=0; }
    std::lock_guard<std::mutex> lock(g_ConfigMutex);
    if(g_ActiveConfig.masterEnabled && !cfg.masterEnabled) {
        std::lock_guard<std::mutex> state(g_StateMutex);
        for(auto& stream:alpha::streams) stream.reset();
    }
    g_ActiveConfig=cfg;
}
void InitSettings() {
    ReadConfig();
    LARGE_INTEGER counter{};
    QueryPerformanceCounter(&counter);
    for(int h=0;h<2;++h) {
        alpha::streams[h]={};
        alpha::streams[h].gen=(uint64_t(counter.QuadPart)&0x7ffffffffffffULL)+(uint64_t(h)<<51);
    }
    alpha::start();
}
void PollSettings() {
    static uint64_t last=0;
    auto now=GetTickCount64();
    if(now-last<200) return;
    last=now;
    ReadConfig();
    // Query properties on RunFrame, outside the input hook and its mutex.
    std::pair<vr::VRInputComponentHandle_t,HandleInfo> list[8]{};
    int n=0;
    {
        std::lock_guard<std::mutex> lock(g_StateMutex);
        if(g_HandleInfo.size()>8) return;
        for(auto& kv:g_HandleInfo) if(kv.second.hand>=0) list[n++]=kv;
    }
    for(int i=0;i<n;++i) {
        auto& [key,info]=list[i];
        auto c=info.container;
        auto props=vr::VRProperties();
        bool ok=false;
        if(props && c!=vr::k_ulInvalidPropertyContainer) {
            char model[128]{},type[128]{};
            vr::ETrackedPropertyError e1{},e2{};
            props->GetStringProperty(c,vr::Prop_ModelNumber_String,model,sizeof model,&e1);
            props->GetStringProperty(c,vr::Prop_ControllerType_String,type,sizeof type,&e2);
            int role=props->GetInt32Property(c,vr::Prop_ControllerRoleHint_Int32);
            ok=!e1 && !e2 && alpha::identity(info.hand,model,type,role);
        }
        std::lock_guard<std::mutex> lock(g_StateMutex);
        auto it=g_HandleInfo.find(key);
        if(it!=g_HandleInfo.end() && it->second.container==c && it->second.hand==info.hand) {
            if(it->second.verified!=ok) alpha::streams[info.hand].reset();
            it->second.verified=ok;
        }
    }
}
void CleanupSettings() { alpha::stop(); }""")
    cpp.write_text(s, encoding="utf8")
    with (SRC / "driver/CMakeLists.txt").open("a", encoding="utf8") as cm:
        cm.write("""
# PINKY_WIP
target_include_directories(driver_roy_finger_smoother PRIVATE "${LAB}/alpha")
add_executable(alpha_test "${LAB}/alpha/test.cpp")
target_include_directories(alpha_test PRIVATE "${THIRD_PARTY_INC}")
""")


def main():
    if os.name != "nt" or not all(p.resolve().is_relative_to(ROOT) for p in (SRC, BUILD)):
        raise RuntimeError("Windows only, local out/ required")
    export()
    vswhere = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft Visual Studio/Installer/vswhere.exe"
    path = subprocess.check_output([vswhere, "-latest", "-products", "*", "-find",
                                    r"Common7\IDE\CommonExtensions\Microsoft\CMake\CMake\bin\cmake.exe"])
    cmake = path.decode().strip() or "cmake"
    subprocess.run([cmake, "-S", SRC / "driver", "-B", BUILD, "-G", "Visual Studio 17 2022",
                    "-A", "x64", f"-DLAB={ROOT.as_posix()}"], check=True)
    subprocess.run([cmake, "--build", BUILD, "--config", "Release"], check=True)
    subprocess.run([BUILD / "Release/alpha_test.exe"], check=True)


if __name__ == "__main__":
    main()
