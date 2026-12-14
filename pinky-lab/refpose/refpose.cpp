// PINKY_WIP 02L1 (REVIEW_OPUS_5_5_02L 4.1): read-only reference pose reader, a separate small target.
//
//   refpose --mock <scenario> --side right --out <new file>        no OpenVR call at all (tests, dry run)
//   refpose --live --side right --out <new file>                    static OpenHand / Fist / GripLimit
//   refpose --live --side right --out <new file> --dynamic <s>      dynamic R0 / R1 bones for at most 20 s
//
// The live reader is an ordinary background OpenVR application: VR_Init(VRApplication_Background) never starts
// SteamVR (it fails if SteamVR is not already running), it uses its own action manifest (/actions/refpose), and it
// has no shared memory, no driver channel, no hook, no setting and no registration. It reads the bone values of
// the root, the wrist, the pinky chain 21-25 and the pinky aux 30 only; no serial number, device path or desktop
// log is written. It writes one new file (an existing file is never replaced) and exits.
// 02L1 builds it and runs only --mock. --live is for a later author test after a design review.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <openvr.h>
#include "refpose_core.hpp"
#include <filesystem>
#include <fstream>
#include <iostream>
#include <string>

namespace fs = std::filesystem;
using namespace refpose;

namespace {
class Live : public Source {
public:
    explicit Live(fs::path dir) : dir_(std::move(dir)) {}
    ~Live() override { if (running_) vr::VR_Shutdown(); }
    std::string start(const std::string& side) override {
        vr::EVRInitError e{};
        if (!vr::VR_Init(&e, vr::VRApplication_Background))
            return std::string("SteamVR に接続できない: ") + vr::VR_GetVRInitErrorAsEnglishDescription(e);
        running_ = true;
        api_ = vr::VRInput();
        if (!api_) return "IVRInput unavailable";
        if (api_->SetActionManifestPath((dir_ / "refpose_actions.json").u8string().c_str()) != vr::VRInputError_None)
            return "manifest";
        if (api_->GetActionSetHandle("/actions/refpose", &set_.ulActionSet) != vr::VRInputError_None) return "set";
        if (api_->GetActionHandle(("/actions/refpose/in/" + side).c_str(), &action_) != vr::VRInputError_None)
            return "action";
        const auto deadline = GetTickCount64() + 5000;
        while (!active()) {
            if (GetTickCount64() >= deadline) return "スケルトン入力が有効にならない（手と割り当てを確認）";
            Sleep(25);
        }
        return "";
    }
    bool active() override {
        if (api_->UpdateActionState(&set_, sizeof set_, 1) != vr::VRInputError_None) return false;
        vr::InputSkeletalActionData_t d{};
        if (api_->GetSkeletalActionData(action_, &d, sizeof d) != vr::VRInputError_None) return false;
        origin_ = d.activeOrigin;
        return d.bActive;
    }
    Origin origin() override {
        Origin g;
        vr::InputOriginInfo_t info{};
        if (origin_ == vr::k_ulInvalidInputValueHandle ||
            api_->GetOriginTrackedDeviceInfo(origin_, &info, sizeof info) != vr::VRInputError_None)
            return g;
        g.ok = true;
        g.device = info.devicePath;
        g.index = info.trackedDeviceIndex;
        if (auto* sys = vr::VRSystem()) {
            g.role = static_cast<int>(sys->GetControllerRoleForTrackedDeviceIndex(info.trackedDeviceIndex));
            char buf[64]{};
            sys->GetStringTrackedDeviceProperty(info.trackedDeviceIndex, vr::Prop_ControllerType_String, buf, sizeof buf);
            g.type = buf;
        }
        return g;
    }
    vr::EVRInputError boneCount(uint32_t& n) override { return api_->GetBoneCount(action_, &n); }
    vr::EVRInputError hierarchy(vr::BoneIndex_t* p, uint32_t n) override {
        return api_->GetBoneHierarchy(action_, p, n);
    }
    vr::EVRInputError reference(vr::EVRSkeletalTransformSpace s, vr::EVRSkeletalReferencePose p, Bone* b,
                                uint32_t n) override {
        return api_->GetSkeletalReferenceTransforms(action_, s, p, b, n);
    }
    vr::EVRInputError dynamic(vr::EVRSkeletalTransformSpace s, vr::EVRSkeletalMotionRange r, Bone* b,
                              uint32_t n) override {
        return api_->GetSkeletalBoneData(action_, s, r, b, n);
    }
    uint64_t now() override { return GetTickCount64(); }
    void wait(unsigned ms) override { Sleep(ms); }
    std::string name() const override { return "live"; }

private:
    fs::path dir_;
    bool running_ = false;
    vr::IVRInput* api_ = nullptr;
    vr::VRActiveActionSet_t set_{};
    vr::VRActionHandle_t action_{};
    vr::VRInputValueHandle_t origin_ = vr::k_ulInvalidInputValueHandle;
};

int usage() {
    std::cerr << "refpose --mock <scenario>|--live --side left|right --out <new file> [--dynamic <seconds>]\n"
                 "scenarios: ok missing_fist nan_fist identical fist_equals_open wrong_hand switch bones30 parent "
                 "inactive model_mismatch\n";
    return 2;
}
}  // namespace

int main(int argc, char** argv) {
    std::string mock, side, out;
    bool live = false;
    unsigned seconds = 0;
    for (int i = 1; i < argc; ++i) {
        std::string a = argv[i];
        auto next = [&]() -> std::string { return i + 1 < argc ? argv[++i] : ""; };
        if (a == "--mock") mock = next();
        else if (a == "--live") live = true;
        else if (a == "--side") side = next();
        else if (a == "--out") out = next();
        else if (a == "--dynamic") seconds = static_cast<unsigned>(std::stoul(next()));
        else return usage();
    }
    if ((live == !mock.empty()) || (side != "left" && side != "right") || out.empty()) return usage();
    if (fs::exists(out)) {
        std::cerr << "refuse: the output file exists (never replaced)\n";
        return 3;
    }
    try {
        wchar_t self[MAX_PATH]{};
        GetModuleFileNameW(nullptr, self, MAX_PATH);
        Mock m(mock);
        Live l(fs::path(self).parent_path());
        Source& s = live ? static_cast<Source&>(l) : static_cast<Source&>(m);
        Report r = seconds ? read_dynamic(s, side, seconds) : read_static(s, side);
        std::ofstream f(out, std::ios::binary);
        write_json(f, r);
        if (!f) throw std::runtime_error("write failed");
        std::cout << (r.start_error.empty() ? "read " : "not read: " + r.start_error + " ") << out << "\n";
        return r.start_error.empty() ? 0 : 1;
    } catch (const std::exception& e) {
        std::cerr << e.what() << "\n";
        return 1;
    }
}
