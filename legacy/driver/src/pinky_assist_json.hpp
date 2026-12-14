// File: driver/src/pinky_assist_json.hpp
// PINKY_WIP: pinky assist settings file (not reviewed yet; do not publish).
//
// pinky_assist.json sits next to config.json (%APPDATA%\RoyFingerSmoother on Windows). config.json is never
// read or written for the pinky assist: the released settings app drops unknown keys when it saves.
// The driver reads this file at startup (and on Linux whenever it changes), so the assist works without the
// settings app. A missing file, a missing key or an unusable value falls back to the default: assist off.
//
// {
//   "version": 1,
//   "left":  { "enabled": false, "lowDeadzone": 0.08, "highDeadzone": 0.7, "curveGamma": 1.0,
//              "hysteresisEnabled": false, "hystEnterThreshold": 0.75, "hystExitThreshold": 0.55,
//              "couplingEnabled": false, "couplingGain": 0.9, "couplingLagCutoffHz": 8.0,
//              "couplingMode": "max" | "hybrid", "couplingPinkyWeight": 0.5,
//              "auxMode": "keep" | "wrist24" | "wrist25" | "rootWrist24" | "rootWrist25",
//              "reconstructMode": "curlJoints" | "fullPose",
//              "calib": { "withController": <range>, "withoutController": <range> } },
//   "right": { ... }
// }
// <range> = { "pinkyOpen": [<pose> x4], "pinkyUserMax": [...], "pinkyFullFist": [...],
//             "ringOpen": [...], "ringFullFist": [...] }       (a range is valid only if all five are usable)
// <pose>  = { "pos": [x, y, z], "quat": [w, x, y, z] }
#pragma once
#include <nlohmann/json.hpp>

#include <cmath>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <string>

#include "pinky_assist_shared.hpp"

namespace RoyPinkyAssist {

inline constexpr int kSettingsFileVersion = 1;
inline constexpr const char* kSettingsFileName = "pinky_assist.json";

struct PinkyAssistSettings {
    HandPinkyAssistConfig left;
    HandPinkyAssistConfig right;
};

inline PoseData MakeIdentityPose() {
    PoseData p{};
    p.pos[3] = 1.0f;
    p.quat[0] = 1.0f;
    return p;
}

inline HandPinkyAssistConfig MakeDefaultHandAssistConfig() {
    HandPinkyAssistConfig c{};
    c.enabled = 0;
    c.lowDeadzone = 0.08f;
    c.highDeadzone = 0.70f;
    c.curveGamma = 1.0f;
    c.hysteresisEnabled = 0;
    c.hystEnterThreshold = 0.75f;
    c.hystExitThreshold = 0.55f;
    c.couplingEnabled = 0;
    c.couplingGain = 0.90f;
    c.couplingLagCutoffHz = 8.0f;
    c.couplingMode = Coupling_Max;
    c.couplingPinkyWeight = 0.5f;
    c.auxMode = AuxMode_Keep;
    c.reconstructMode = Reconstruct_CurlJoints;
    for (auto& range : c.calib) {
        range.valid = 0;
        for (int i = 0; i < kPinkyBoneCount; ++i) {
            range.pinkyOpen[i] = range.pinkyUserMax[i] = range.pinkyFullFist[i] = MakeIdentityPose();
        }
        for (int i = 0; i < kRingBoneCount; ++i) {
            range.ringOpen[i] = range.ringFullFist[i] = MakeIdentityPose();
        }
    }
    return c;
}

inline PinkyAssistSettings MakeDefaultSettings() {
    return {MakeDefaultHandAssistConfig(), MakeDefaultHandAssistConfig()};
}

namespace detail {

inline void ReadBool(const nlohmann::json& j, const char* key, uint32_t& out) {
    auto it = j.find(key);
    if (it != j.end() && it->is_boolean()) out = it->get<bool>() ? 1u : 0u;
}

// Only finite numbers are taken (the range is enforced later, by PrepareHand)
inline void ReadFloat(const nlohmann::json& j, const char* key, float& out) {
    auto it = j.find(key);
    if (it == j.end() || !it->is_number()) return;
    const double v = it->get<double>();
    if (std::isfinite(v) && std::fabs(v) < 1e6) out = static_cast<float>(v);
}

inline void ReadEnum(const nlohmann::json& j, const char* key, const char* const* names, uint32_t count, uint32_t& out) {
    auto it = j.find(key);
    if (it == j.end() || !it->is_string()) return;
    const std::string s = it->get<std::string>();
    for (uint32_t i = 0; i < count; ++i) {
        if (s == names[i]) {
            out = i;
            return;
        }
    }
}

inline const char* const kCouplingModeNames[Coupling_Count] = {"max", "hybrid"};
inline const char* const kAuxModeNames[AuxMode_Count] = {"keep", "wrist24", "wrist25", "rootWrist24", "rootWrist25"};
inline const char* const kReconstructModeNames[Reconstruct_Count] = {"curlJoints", "fullPose"};

inline bool ReadFiniteArray(const nlohmann::json& j, size_t n, float* out) {
    if (!j.is_array() || j.size() != n) return false;
    for (size_t i = 0; i < n; ++i) {
        if (!j[i].is_number()) return false;
        const double v = j[i].get<double>();
        if (!std::isfinite(v) || std::fabs(v) > 1e3) return false;
        out[i] = static_cast<float>(v);
    }
    return true;
}

inline bool ReadPose(const nlohmann::json& j, PoseData& out) {
    if (!j.is_object() || !j.contains("pos") || !j.contains("quat")) return false;
    PoseData p = MakeIdentityPose();
    if (!ReadFiniteArray(j["pos"], 3, p.pos) || !ReadFiniteArray(j["quat"], 4, p.quat)) return false;
    const float n2 = p.quat[0] * p.quat[0] + p.quat[1] * p.quat[1] + p.quat[2] * p.quat[2] + p.quat[3] * p.quat[3];
    if (!(n2 > 0.25f && n2 < 4.0f)) return false;  // roughly unit length (PrepareHand normalizes it)
    p.pos[3] = 1.0f;
    out = p;
    return true;
}

inline bool ReadPoses(const nlohmann::json& j, const char* key, int count, PoseData* out) {
    auto it = j.find(key);
    if (it == j.end() || !it->is_array() || static_cast<int>(it->size()) != count) return false;
    for (int i = 0; i < count; ++i) {
        if (!ReadPose((*it)[i], out[i])) return false;
    }
    return true;
}

// All five pose sets must be usable; otherwise the range stays uncalibrated (assist inactive for it)
inline void ReadRange(const nlohmann::json& j, MotionRangeCalib& out) {
    if (!j.is_object()) return;
    MotionRangeCalib r = out;
    const bool ok = ReadPoses(j, "pinkyOpen", kPinkyBoneCount, r.pinkyOpen) &&
                    ReadPoses(j, "pinkyUserMax", kPinkyBoneCount, r.pinkyUserMax) &&
                    ReadPoses(j, "pinkyFullFist", kPinkyBoneCount, r.pinkyFullFist) &&
                    ReadPoses(j, "ringOpen", kRingBoneCount, r.ringOpen) &&
                    ReadPoses(j, "ringFullFist", kRingBoneCount, r.ringFullFist);
    if (!ok) return;
    r.valid = 1;
    out = r;
}

inline void ReadHand(const nlohmann::json& j, HandPinkyAssistConfig& out) {
    if (!j.is_object()) return;
    ReadBool(j, "enabled", out.enabled);
    ReadFloat(j, "lowDeadzone", out.lowDeadzone);
    ReadFloat(j, "highDeadzone", out.highDeadzone);
    ReadFloat(j, "curveGamma", out.curveGamma);
    ReadBool(j, "hysteresisEnabled", out.hysteresisEnabled);
    ReadFloat(j, "hystEnterThreshold", out.hystEnterThreshold);
    ReadFloat(j, "hystExitThreshold", out.hystExitThreshold);
    ReadBool(j, "couplingEnabled", out.couplingEnabled);
    ReadFloat(j, "couplingGain", out.couplingGain);
    ReadFloat(j, "couplingLagCutoffHz", out.couplingLagCutoffHz);
    ReadEnum(j, "couplingMode", kCouplingModeNames, Coupling_Count, out.couplingMode);
    ReadFloat(j, "couplingPinkyWeight", out.couplingPinkyWeight);
    ReadEnum(j, "auxMode", kAuxModeNames, AuxMode_Count, out.auxMode);
    ReadEnum(j, "reconstructMode", kReconstructModeNames, Reconstruct_Count, out.reconstructMode);
    auto calib = j.find("calib");
    if (calib != j.end() && calib->is_object()) {
        if (calib->contains("withController")) ReadRange((*calib)["withController"], out.calib[0]);
        if (calib->contains("withoutController")) ReadRange((*calib)["withoutController"], out.calib[1]);
    }
}

inline double Round6(float v) { return std::round(static_cast<double>(v) * 1e6) / 1e6; }

inline nlohmann::ordered_json PoseToJson(const PoseData& p) {
    return {{"pos", {Round6(p.pos[0]), Round6(p.pos[1]), Round6(p.pos[2])}},
            {"quat", {Round6(p.quat[0]), Round6(p.quat[1]), Round6(p.quat[2]), Round6(p.quat[3])}}};
}

inline nlohmann::ordered_json PosesToJson(const PoseData* p, int count) {
    nlohmann::ordered_json a = nlohmann::ordered_json::array();
    for (int i = 0; i < count; ++i) a.push_back(PoseToJson(p[i]));
    return a;
}

inline nlohmann::ordered_json RangeToJson(const MotionRangeCalib& r) {
    return {{"pinkyOpen", PosesToJson(r.pinkyOpen, kPinkyBoneCount)},
            {"pinkyUserMax", PosesToJson(r.pinkyUserMax, kPinkyBoneCount)},
            {"pinkyFullFist", PosesToJson(r.pinkyFullFist, kPinkyBoneCount)},
            {"ringOpen", PosesToJson(r.ringOpen, kRingBoneCount)},
            {"ringFullFist", PosesToJson(r.ringFullFist, kRingBoneCount)}};
}

inline nlohmann::ordered_json HandToJson(const HandPinkyAssistConfig& c) {
    const auto r3 = [](float v) { return std::round(static_cast<double>(v) * 1000.0) / 1000.0; };
    nlohmann::ordered_json j;
    j["enabled"] = c.enabled != 0;
    j["lowDeadzone"] = r3(c.lowDeadzone);
    j["highDeadzone"] = r3(c.highDeadzone);
    j["curveGamma"] = r3(c.curveGamma);
    j["hysteresisEnabled"] = c.hysteresisEnabled != 0;
    j["hystEnterThreshold"] = r3(c.hystEnterThreshold);
    j["hystExitThreshold"] = r3(c.hystExitThreshold);
    j["couplingEnabled"] = c.couplingEnabled != 0;
    j["couplingGain"] = r3(c.couplingGain);
    j["couplingLagCutoffHz"] = r3(c.couplingLagCutoffHz);
    j["couplingMode"] = kCouplingModeNames[c.couplingMode < Coupling_Count ? c.couplingMode : 0];
    j["couplingPinkyWeight"] = r3(c.couplingPinkyWeight);
    j["auxMode"] = kAuxModeNames[c.auxMode < AuxMode_Count ? c.auxMode : 0];
    j["reconstructMode"] = kReconstructModeNames[c.reconstructMode < Reconstruct_Count ? c.reconstructMode : 0];
    nlohmann::ordered_json calib = nlohmann::ordered_json::object();
    if (c.calib[0].valid) calib["withController"] = RangeToJson(c.calib[0]);
    if (c.calib[1].valid) calib["withoutController"] = RangeToJson(c.calib[1]);
    j["calib"] = calib;
    return j;
}

}  // namespace detail

// Missing keys keep the values already in out (start from MakeDefaultSettings()). false = not a JSON object.
inline bool ParseSettingsJson(const nlohmann::json& root, PinkyAssistSettings& out) {
    if (!root.is_object()) return false;
    if (root.contains("left")) detail::ReadHand(root["left"], out.left);
    if (root.contains("right")) detail::ReadHand(root["right"], out.right);
    return true;
}

inline nlohmann::ordered_json SettingsToJson(const PinkyAssistSettings& s) {
    nlohmann::ordered_json j;
    j["version"] = kSettingsFileVersion;
    j["left"] = detail::HandToJson(s.left);
    j["right"] = detail::HandToJson(s.right);
    return j;
}

// true = the file was read and parsed into out (defaults for whatever it lacks).
// false = missing, unreadable or not valid JSON: out is set to the defaults (assist off).
inline bool LoadSettingsFile(const std::filesystem::path& path, PinkyAssistSettings& out) {
    out = MakeDefaultSettings();
    try {
        std::ifstream ifs(path);
        if (!ifs.is_open()) return false;
        nlohmann::json j;
        ifs >> j;
        PinkyAssistSettings parsed = MakeDefaultSettings();
        if (!ParseSettingsJson(j, parsed)) return false;
        out = parsed;
        return true;
    } catch (...) {
        out = MakeDefaultSettings();
        return false;
    }
}

}  // namespace RoyPinkyAssist
