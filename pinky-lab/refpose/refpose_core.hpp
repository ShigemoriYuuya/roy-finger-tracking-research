// PINKY_WIP 02L1 (REVIEW_OPUS_5_5_02L 4.1): core of the read-only reference pose reader.
// No Windows API, no shared memory, no driver, no file other than the caller's stream. The OpenVR types come from
// the pinned SDK header (out/sdk/openvr.h, v2.12.14); the calls go through Source so that the mock and the live
// reader run the same checks.
#pragma once
#include <openvr.h>
#include <array>
#include <cmath>
#include <cstdint>
#include <map>
#include <ostream>
#include <string>
#include <vector>

namespace refpose {
using Bone = vr::VRBoneTransform_t;
inline constexpr uint32_t kBones = 31;
// The parent table of the 31-bone OpenVR hand (assist_calib.PARENT).
inline constexpr int kParent[kBones] = {-1, 0, 1, 2, 3, 4, 1, 6, 7, 8, 9, 1, 11, 12, 13, 14,
                                        1, 16, 17, 18, 19, 1, 21, 22, 23, 24, 0, 0, 0, 0, 0};
// Only these bones are written: root 0, wrist 1, the pinky chain 21-25 and the pinky aux 30.
inline constexpr int kKept[] = {0, 1, 21, 22, 23, 24, 25, 30};
inline constexpr int kChain[] = {21, 22, 23, 24, 25};
inline constexpr int kFlex[] = {22, 23, 24};   // the three joints the calibration measures
inline constexpr double kSame = 0.5;          // deg / mm below which two poses are called the same
inline constexpr double kModelTol = 0.5;      // deg / mm: parent chain composed vs the model-space answer

struct Origin {
    bool ok = false;
    uint64_t device = 0;      // input value handle, used only to see whether it changed (never written)
    uint32_t index = vr::k_unTrackedDeviceIndexInvalid;
    int role = 0;             // ETrackedControllerRole
    std::string type;         // Prop_ControllerType_String (e.g. knuckles); no serial, no path
};

class Source {
public:
    virtual ~Source() = default;
    virtual std::string start(const std::string& side) = 0;   // "" when the skeleton action is active
    virtual bool active() = 0;                                 // updates the action state
    virtual Origin origin() = 0;
    virtual vr::EVRInputError boneCount(uint32_t& n) = 0;
    virtual vr::EVRInputError hierarchy(vr::BoneIndex_t* p, uint32_t n) = 0;
    virtual vr::EVRInputError reference(vr::EVRSkeletalTransformSpace s, vr::EVRSkeletalReferencePose p, Bone* b,
                                        uint32_t n) = 0;
    virtual vr::EVRInputError dynamic(vr::EVRSkeletalTransformSpace s, vr::EVRSkeletalMotionRange r, Bone* b,
                                      uint32_t n) = 0;
    virtual uint64_t now() = 0;
    virtual void wait(unsigned ms) = 0;
    virtual std::string name() const = 0;
};

// ---------------------------------------------------------------- small math (w, x, y, z quaternions, metres)
struct Q { double w, x, y, z; };
struct V { double x, y, z; };
inline Q q_of(const Bone& b) { return {b.orientation.w, b.orientation.x, b.orientation.y, b.orientation.z}; }
inline V v_of(const Bone& b) { return {b.position.v[0], b.position.v[1], b.position.v[2]}; }
inline Q mul(Q a, Q b) {
    return {a.w * b.w - a.x * b.x - a.y * b.y - a.z * b.z, a.w * b.x + a.x * b.w + a.y * b.z - a.z * b.y,
            a.w * b.y - a.x * b.z + a.y * b.w + a.z * b.x, a.w * b.z + a.x * b.y - a.y * b.x + a.z * b.w};
}
inline V rot(Q q, V v) {
    Q p = mul(mul(q, {0, v.x, v.y, v.z}), {q.w, -q.x, -q.y, -q.z});
    return {p.x, p.y, p.z};
}
inline double qangle(Q a, Q b) {   // deg between two orientations (atan2 form: exact near 0)
    const Q r = mul({a.w, -a.x, -a.y, -a.z}, b);
    return 2.0 * std::atan2(std::sqrt(r.x * r.x + r.y * r.y + r.z * r.z), std::fabs(r.w)) * 57.29577951308232;
}
inline double dist_mm(V a, V b) {
    return 1000.0 * std::sqrt((a.x - b.x) * (a.x - b.x) + (a.y - b.y) * (a.y - b.y) + (a.z - b.z) * (a.z - b.z));
}
inline bool finite_unit(const Bone& b) {
    const Q q = q_of(b);
    const V v = v_of(b);
    for (double x : {q.w, q.x, q.y, q.z, v.x, v.y, v.z})
        if (!std::isfinite(x)) return false;
    const double n = std::sqrt(q.w * q.w + q.x * q.x + q.y * q.y + q.z * q.z);
    return std::fabs(n - 1.0) < 1e-3 && std::fabs(v.x) < 1.0 && std::fabs(v.y) < 1.0 && std::fabs(v.z) < 1.0;
}

// ---------------------------------------------------------------- one static read
struct PoseRead {
    int error = -1;                 // EVRInputError of the call
    std::array<Bone, kBones> b{};
    std::string status;             // "ok" or why it is unevaluated
};
struct Report {
    std::string source, side, mode = "static";
    std::string start_error;
    Origin before, after;
    uint32_t bone_count = 0;
    int count_error = -1, parent_error = -1;
    std::array<int, kBones> parent{};
    bool parent_ok = false;
    std::map<std::string, std::map<std::string, PoseRead>> poses;   // pose -> space -> read
    std::map<std::string, std::string> status;                     // pose -> ok / unevaluated reason
    std::map<std::string, double> model_err_mm, model_err_deg;      // pose -> parent chain vs model space
    std::vector<std::string> notes;
    // dynamic mode
    struct Row { uint64_t t; bool active, same_origin; int e0, e1; std::array<Bone, kBones> r0, r1; };
    std::vector<Row> rows;
};

inline const char* pose_name(vr::EVRSkeletalReferencePose p) {
    switch (p) {
    case vr::VRSkeletalReferencePose_BindPose: return "BindPose";
    case vr::VRSkeletalReferencePose_OpenHand: return "OpenHand";
    case vr::VRSkeletalReferencePose_Fist: return "Fist";
    default: return "GripLimit";
    }
}

inline int expected_role(const std::string& side) {
    return side == "left" ? vr::TrackedControllerRole_LeftHand : vr::TrackedControllerRole_RightHand;
}

inline bool same_origin(const Origin& a, const Origin& b) {
    return a.ok && b.ok && a.device == b.device && a.index == b.index && a.role == b.role && a.type == b.type;
}

// Model-space transform of bone i from a parent-space array (only the ancestors of the kept bones are needed).
inline void model_of(const std::array<Bone, kBones>& p, int i, Q& q, V& v) {
    if (kParent[i] < 0) { q = q_of(p[i]); v = v_of(p[i]); return; }
    Q pq; V pv;
    model_of(p, kParent[i], pq, pv);
    q = mul(pq, q_of(p[i]));
    V r = rot(pq, v_of(p[i]));
    v = {pv.x + r.x, pv.y + r.y, pv.z + r.z};
}

// Every check that makes a reference unusable; the rest of the report stays (only that part is unevaluated).
inline void judge(Report& r) {
    const bool hand_ok = r.before.ok && r.before.role == expected_role(r.side);
    const bool same = same_origin(r.before, r.after);
    if (!r.before.ok) r.notes.push_back("入力元を確認できない");
    else if (!hand_ok) r.notes.push_back("入力元の手が指定と違う（左右違い）");
    if (r.before.ok && !same) r.notes.push_back("読み取りの途中で入力元が切り替わった");
    if (r.count_error != 0 || r.bone_count != kBones) r.notes.push_back("骨数が 31 ではない");
    if (!r.parent_ok) r.notes.push_back("骨の親表が想定と違う");
    const bool frame_ok = hand_ok && same && r.count_error == 0 && r.bone_count == kBones && r.parent_ok;
    const PoseRead* open = nullptr;
    auto o = r.poses.find("OpenHand");
    if (o != r.poses.end() && o->second.count("Parent")) open = &o->second.at("Parent");
    for (auto& [name, spaces] : r.poses) {          // first every read on its own
        for (auto& [space, rd] : spaces) {
            if (rd.error != 0) { rd.status = "取得できない（OpenVR input error " + std::to_string(rd.error) + "）"; continue; }
            bool fin = true;
            for (int i : kKept) fin = fin && finite_unit(rd.b[i]);
            if (!fin) { rd.status = "異常値（非有限・非単位四元数・1 m 超）"; continue; }
            bool all_same = true;
            for (int i : kChain)
                all_same = all_same && qangle(q_of(rd.b[i]), q_of(rd.b[kChain[0]])) < 1e-6 &&
                           dist_mm(v_of(rd.b[i]), v_of(rd.b[kChain[0]])) < 1e-6;
            if (all_same) { rd.status = "全関節が同じ値"; continue; }
            rd.status = "ok";
        }
    }
    for (auto& [name, spaces] : r.poses) {          // then each pose against the others (OpenHand known by now)
        std::string why;
        auto p = spaces.find("Parent");
        if (p == spaces.end() || p->second.status != "ok") why = p == spaces.end() ? "親空間の読み取りなし" : p->second.status;
        auto m = spaces.find("Model");
        if (why.empty() && m != spaces.end() && m->second.status == "ok") {
            double mm = 0, deg = 0;
            for (int i : kKept) {
                Q q; V v;
                model_of(p->second.b, i, q, v);
                mm = std::max(mm, dist_mm(v, v_of(m->second.b[i])));
                deg = std::max(deg, qangle(q, q_of(m->second.b[i])));
            }
            r.model_err_mm[name] = mm;
            r.model_err_deg[name] = deg;
            if (mm > kModelTol || deg > kModelTol) why = "親空間とモデル空間が整合しない";
        }
        if (why.empty() && name != "OpenHand" && name != "BindPose" && open && open->status == "ok") {
            double most = 0;
            for (int i : kFlex) most = std::max(most, qangle(q_of(p->second.b[i]), q_of(open->b[i])));
            if (most < kSame) why = "OpenHand と同じ姿勢";
        }
        if (why.empty() && !frame_ok) why = "入力元・骨数・親表の確認が通らない";
        r.status[name] = why.empty() ? "ok" : "未評価: " + why;
    }
}

inline Report read_static(Source& s, const std::string& side) {
    Report r;
    r.source = s.name();
    r.side = side;
    r.start_error = s.start(side);
    if (!r.start_error.empty()) return r;
    r.before = s.origin();
    r.count_error = static_cast<int>(s.boneCount(r.bone_count));
    std::array<vr::BoneIndex_t, kBones> par{};
    r.parent_error = r.bone_count == kBones ? static_cast<int>(s.hierarchy(par.data(), kBones)) : -1;
    r.parent_ok = r.parent_error == 0;
    for (uint32_t i = 0; i < kBones; ++i) {
        r.parent[i] = r.parent_error == 0 ? static_cast<int>(static_cast<int16_t>(par[i])) : -2;
        r.parent_ok = r.parent_ok && r.parent[i] == kParent[i];
    }
    if (r.bone_count == kBones) {
        for (auto pose : {vr::VRSkeletalReferencePose_BindPose, vr::VRSkeletalReferencePose_OpenHand,
                          vr::VRSkeletalReferencePose_Fist, vr::VRSkeletalReferencePose_GripLimit}) {
            for (auto space : {vr::VRSkeletalTransformSpace_Parent, vr::VRSkeletalTransformSpace_Model}) {
                PoseRead rd;
                rd.error = static_cast<int>(s.reference(space, pose, rd.b.data(), kBones));
                r.poses[pose_name(pose)][space == vr::VRSkeletalTransformSpace_Parent ? "Parent" : "Model"] = rd;
            }
        }
    }
    s.active();
    r.after = s.origin();
    judge(r);
    return r;
}

// The dynamic R0 / R1 bones for a short time (a separate mode; at most 20 s, one row per ~11 ms).
inline Report read_dynamic(Source& s, const std::string& side, unsigned seconds) {
    Report r;
    r.mode = "dynamic";
    r.source = s.name();
    r.side = side;
    r.start_error = s.start(side);
    if (!r.start_error.empty()) return r;
    r.before = s.origin();
    r.count_error = static_cast<int>(s.boneCount(r.bone_count));
    if (seconds > 20) seconds = 20;
    const uint64_t t0 = s.now();
    while (s.now() - t0 < seconds * 1000ull && r.bone_count == kBones) {
        Report::Row row{};
        row.t = s.now() - t0;
        row.active = s.active();
        row.same_origin = same_origin(r.before, s.origin());
        row.e0 = static_cast<int>(s.dynamic(vr::VRSkeletalTransformSpace_Parent,
                                            vr::VRSkeletalMotionRange_WithController, row.r0.data(), kBones));
        row.e1 = static_cast<int>(s.dynamic(vr::VRSkeletalTransformSpace_Parent,
                                            vr::VRSkeletalMotionRange_WithoutController, row.r1.data(), kBones));
        r.rows.push_back(row);
        if (!row.active || !row.same_origin) break;
        s.wait(11);
    }
    r.after = s.origin();
    const bool hand_ok = r.before.ok && r.before.role == expected_role(side);
    if (!hand_ok) r.notes.push_back("入力元の手が指定と違う（左右違い）");
    if (!same_origin(r.before, r.after) || (!r.rows.empty() && !r.rows.back().same_origin))
        r.notes.push_back("記録の途中で入力元が切り替わった（以降は記録しない）");
    if (!r.rows.empty() && !r.rows.back().active) r.notes.push_back("記録の途中で入力が無効になった");
    return r;
}

// ---------------------------------------------------------------- JSON
inline void bones_json(std::ostream& o, const std::array<Bone, kBones>& b) {
    o << '{';
    bool first = true;
    for (int i : kKept) {
        o << (first ? "" : ",") << '"' << i << "\":";
        first = false;
        const Q q = q_of(b[i]);
        const V v = v_of(b[i]);
        bool fin = true;
        for (double x : {q.w, q.x, q.y, q.z, v.x, v.y, v.z}) fin = fin && std::isfinite(x);
        if (!fin) { o << "null"; continue; }
        o << '[' << v.x << ',' << v.y << ',' << v.z << ',' << q.w << ',' << q.x << ',' << q.y << ',' << q.z << ']';
    }
    o << '}';
}
inline void str_json(std::ostream& o, const std::string& s) {
    o << '"';
    for (char c : s) {
        if (c == '"' || c == '\\') o << '\\' << c;
        else if (static_cast<unsigned char>(c) < 0x20) o << ' ';
        else o << c;
    }
    o << '"';
}
inline void origin_json(std::ostream& o, const Origin& g) {
    o << "{\"ok\":" << (g.ok ? "true" : "false") << ",\"index\":" << g.index << ",\"role\":" << g.role
      << ",\"type\":";
    str_json(o, g.type);
    o << '}';
}
inline void write_json(std::ostream& o, const Report& r) {
    o.precision(9);
    o << "{\"tool\":\"refpose\",\"version\":\"02L1\",\"mode\":";
    str_json(o, r.mode);
    o << ",\"source\":";
    str_json(o, r.source);
    o << ",\"side\":";
    str_json(o, r.side);
    o << ",\"units\":{\"position\":\"m\",\"rotation\":\"quaternion w,x,y,z\",\"Parent\":\"relative to the parent bone"
         "\",\"Model\":\"relative to the skeleton root (bone 0)\"},\"bones\":[0,1,21,22,23,24,25,30]";
    o << ",\"start_error\":";
    str_json(o, r.start_error);
    o << ",\"origin_before\":";
    origin_json(o, r.before);
    o << ",\"origin_after\":";
    origin_json(o, r.after);
    o << ",\"same_origin\":" << (same_origin(r.before, r.after) ? "true" : "false");
    o << ",\"bone_count\":" << r.bone_count << ",\"count_error\":" << r.count_error;
    o << ",\"parent_error\":" << r.parent_error << ",\"parent_ok\":" << (r.parent_ok ? "true" : "false")
      << ",\"parent\":[";
    for (uint32_t i = 0; i < kBones; ++i) o << (i ? "," : "") << r.parent[i];
    o << "],\"poses\":{";
    bool fp = true;
    for (const auto& [name, spaces] : r.poses) {
        o << (fp ? "" : ",") << '"' << name << "\":{";
        fp = false;
        bool fs = true;
        for (const auto& [space, rd] : spaces) {
            o << (fs ? "" : ",") << '"' << space << "\":{\"error\":" << rd.error << ",\"status\":";
            fs = false;
            str_json(o, rd.status);
            o << ",\"bones\":";
            if (rd.error == 0) bones_json(o, rd.b);
            else o << "null";
            o << '}';
        }
        o << '}';
    }
    o << "},\"status\":{";
    bool f1 = true;
    for (const auto& [name, st] : r.status) {
        o << (f1 ? "" : ",") << '"' << name << "\":";
        f1 = false;
        str_json(o, st);
    }
    o << "},\"model_err_mm\":{";
    f1 = true;
    for (const auto& [name, x] : r.model_err_mm) { o << (f1 ? "" : ",") << '"' << name << "\":" << x; f1 = false; }
    o << "},\"model_err_deg\":{";
    f1 = true;
    for (const auto& [name, x] : r.model_err_deg) { o << (f1 ? "" : ",") << '"' << name << "\":" << x; f1 = false; }
    o << "},\"notes\":[";
    for (size_t i = 0; i < r.notes.size(); ++i) { o << (i ? "," : ""); str_json(o, r.notes[i]); }
    o << "],\"rows\":[";
    for (size_t i = 0; i < r.rows.size(); ++i) {
        const auto& w = r.rows[i];
        o << (i ? "," : "") << "{\"t\":" << w.t << ",\"active\":" << (w.active ? "true" : "false")
          << ",\"same_origin\":" << (w.same_origin ? "true" : "false") << ",\"r0\":";
        if (w.e0 == 0) bones_json(o, w.r0); else o << "null";
        o << ",\"r1\":";
        if (w.e1 == 0) bones_json(o, w.r1); else o << "null";
        o << '}';
    }
    o << "]}\n";
}

// ---------------------------------------------------------------- mock (tests and the dry run; no OpenVR call)
// A plausible right hand: bones along +x, the pinky joints flexing about their local z. OpenHand 0 deg, Fist
// 60 / 80 / 70 deg, GripLimit 40 / 50 / 45 deg. Only for checking the reader itself; never a real reference.
class Mock : public Source {
public:
    explicit Mock(std::string scenario) : sc(std::move(scenario)) {}
    std::string start(const std::string& side) override {
        side_ = side;
        if (sc == "inactive") return "スケルトン入力が有効にならない（手と割り当てを確認）";
        return "";
    }
    bool active() override { ++reads; return true; }
    Origin origin() override {
        Origin g;
        g.ok = true;
        g.device = (sc == "switch" && reads > 0) ? 0x2222 : 0x1111;
        g.index = (sc == "switch" && reads > 0) ? 4 : 3;
        g.role = expected_role(sc == "wrong_hand" ? (side_ == "left" ? "right" : "left") : side_);
        g.type = "mock";
        return g;
    }
    vr::EVRInputError boneCount(uint32_t& n) override { n = sc == "bones30" ? 30 : kBones; return vr::VRInputError_None; }
    vr::EVRInputError hierarchy(vr::BoneIndex_t* p, uint32_t n) override {
        for (uint32_t i = 0; i < n; ++i) p[i] = static_cast<vr::BoneIndex_t>(kParent[i]);
        if (sc == "parent") p[23] = 21;
        return vr::VRInputError_None;
    }
    vr::EVRInputError reference(vr::EVRSkeletalTransformSpace s, vr::EVRSkeletalReferencePose pose, Bone* b,
                                uint32_t n) override {
        if (n != kBones) return vr::VRInputError_InvalidParam;
        if (sc == "missing_fist" && pose == vr::VRSkeletalReferencePose_Fist) return vr::VRInputError_InvalidSkeleton;
        double deg[3] = {0, 0, 0};
        if (pose == vr::VRSkeletalReferencePose_Fist && sc != "fist_equals_open") { deg[0] = 60; deg[1] = 80; deg[2] = 70; }
        if (pose == vr::VRSkeletalReferencePose_GripLimit) { deg[0] = 40; deg[1] = 50; deg[2] = 45; }
        std::array<Bone, kBones> par = hand(deg);
        if (sc == "identical" && pose == vr::VRSkeletalReferencePose_Fist)
            for (int i : kChain) par[i] = par[21];
        if (sc == "nan_fist" && pose == vr::VRSkeletalReferencePose_Fist) par[23].orientation.w = std::nanf("");
        if (s == vr::VRSkeletalTransformSpace_Parent) {
            for (uint32_t i = 0; i < n; ++i) b[i] = par[i];
            return vr::VRInputError_None;
        }
        for (uint32_t i = 0; i < n; ++i) {
            Q q; V v;
            model_of(par, static_cast<int>(i), q, v);
            b[i].orientation = {static_cast<float>(q.w), static_cast<float>(q.x), static_cast<float>(q.y),
                                static_cast<float>(q.z)};
            b[i].position = {{static_cast<float>(v.x), static_cast<float>(v.y), static_cast<float>(v.z), 1.f}};
        }
        if (sc == "model_mismatch") b[24].position.v[1] += 0.004f;
        return vr::VRInputError_None;
    }
    vr::EVRInputError dynamic(vr::EVRSkeletalTransformSpace, vr::EVRSkeletalMotionRange range, Bone* b,
                              uint32_t n) override {
        const double c = 0.5 - 0.5 * std::cos(clock_ / 1000.0 * 2.0);   // open / close
        const double k = range == vr::VRSkeletalMotionRange_WithoutController ? 1.0 : 0.6;
        double deg[3] = {60 * c * k, 80 * c * k, 70 * c * k};
        auto par = hand(deg);
        for (uint32_t i = 0; i < n; ++i) b[i] = par[i];
        return vr::VRInputError_None;
    }
    uint64_t now() override { return clock_; }
    void wait(unsigned ms) override { clock_ += ms; }
    std::string name() const override { return "mock:" + sc; }

private:
    std::string sc, side_ = "right";
    int reads = 0;
    uint64_t clock_ = 0;
    static Bone make(double x, double y, double z, double zdeg) {
        Bone b{};
        const double h = zdeg * 0.008726646259971648;
        b.orientation = {static_cast<float>(std::cos(h)), 0.f, 0.f, static_cast<float>(std::sin(h))};
        b.position = {{static_cast<float>(x), static_cast<float>(y), static_cast<float>(z), 1.f}};
        return b;
    }
    static std::array<Bone, kBones> hand(const double deg[3]) {
        std::array<Bone, kBones> p{};
        for (uint32_t i = 0; i < kBones; ++i) p[i] = make(0.03, 0.0, 0.002 * (i % 5), 0);
        p[0] = make(0, 0, 0, 0);
        p[1] = make(0.0, 0.0, 0.0, 0);
        p[21] = make(0.03, -0.01, -0.03, 5);
        p[22] = make(0.045, 0, 0, deg[0]);
        p[23] = make(0.030, 0, 0, deg[1]);
        p[24] = make(0.020, 0, 0, deg[2]);
        p[25] = make(0.018, 0, 0, 0);
        p[30] = make(0.08, -0.02, -0.04, 30);
        return p;
    }
};
}  // namespace refpose
