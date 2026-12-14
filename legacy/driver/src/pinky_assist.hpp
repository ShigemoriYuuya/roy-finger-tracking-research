// File: driver/src/pinky_assist.hpp
// PINKY_WIP: pinky assist computation (not reviewed yet; do not publish).
//
// Header-only so tests/pinky_assist_tests.cpp can test it without SteamVR. No allocation, no I/O, no locks:
// Process() runs on the vrserver input thread inside the UpdateSkeletonComponent hook.
//
// Pipeline per frame (design spec + neon's review of 2026-12-12):
//   raw 31 bones -> curl t (signed twist about calibrated axes) -> A remap (deadzones + gamma)
//   -> C ring coupling -> B hysteresis -> rebuild pinky bones -> rebuild aux 30 -> (existing 1-Euro filter)
//
// Calibration poses are turned into a PreparedHand off the hook thread (PrepareHand), which also sanitizes
// every parameter, so Process() never sees a NaN setting.
#pragma once
#include <openvr_driver.h>

#include <algorithm>
#include <cmath>
#include <cstdint>

#include "pinky_assist_shared.hpp"

namespace RoyPinkyAssist {

using Quat = vr::HmdQuaternionf_t;
using Bone = vr::VRBoneTransform_t;

inline constexpr int kHandBoneCount = 31;
inline constexpr float kPi = 3.14159265358979323846f;
// A joint whose calibrated open -> max rotation is smaller than this has an axis dominated by noise:
// it is left out of the curl estimate (neon, 2026-12-12)
inline constexpr float kMinJointSpanRad = 3.0f * kPi / 180.0f;
inline constexpr float kMaxCurlT = 1.5f;    // the user may curl past the calibrated maximum
inline constexpr float kNominalDt = 1.0f / 90.0f;
inline constexpr float kMaxDt = 0.1f;

// Defaults (also used when a stored value is not finite)
inline constexpr float kDefLowDeadzone = 0.08f;
inline constexpr float kDefHighDeadzone = 0.70f;
inline constexpr float kDefCurveGamma = 1.0f;
inline constexpr float kDefHystEnter = 0.75f;
inline constexpr float kDefHystExit = 0.55f;
inline constexpr float kDefCouplingGain = 0.90f;
inline constexpr float kDefCouplingCutoffHz = 8.0f;
inline constexpr float kDefCouplingPinkyWeight = 0.5f;

// -----------------------------------------------------------------------------
// Quaternion / transform math
// -----------------------------------------------------------------------------
inline bool IsFiniteQuat(const Quat& q) {
    return std::isfinite(q.w) && std::isfinite(q.x) && std::isfinite(q.y) && std::isfinite(q.z);
}

inline bool IsFiniteBone(const Bone& b) {
    return IsFiniteQuat(b.orientation) && std::isfinite(b.position.v[0]) &&
           std::isfinite(b.position.v[1]) && std::isfinite(b.position.v[2]);
}

inline bool AllBonesFinite(const Bone* bones) {
    for (int i = 0; i < kHandBoneCount; ++i) {
        if (!IsFiniteBone(bones[i])) return false;
    }
    return true;
}

// Unit quaternion; identity for a non-finite or (near) zero input
inline Quat NormalizeQuat(const Quat& q) {
    if (!IsFiniteQuat(q)) return {1.0f, 0.0f, 0.0f, 0.0f};
    const float n = std::sqrt(q.w * q.w + q.x * q.x + q.y * q.y + q.z * q.z);
    if (!std::isfinite(n) || n < 1e-6f) return {1.0f, 0.0f, 0.0f, 0.0f};
    const float inv = 1.0f / n;
    return {q.w * inv, q.x * inv, q.y * inv, q.z * inv};
}

inline Quat QuatConj(const Quat& q) { return {q.w, -q.x, -q.y, -q.z}; }

inline Quat QuatMul(const Quat& a, const Quat& b) {
    return {
        a.w * b.w - a.x * b.x - a.y * b.y - a.z * b.z,
        a.w * b.x + a.x * b.w + a.y * b.z - a.z * b.y,
        a.w * b.y - a.x * b.z + a.y * b.w + a.z * b.x,
        a.w * b.z + a.x * b.y - a.y * b.x + a.z * b.w};
}

inline float QuatDot(const Quat& a, const Quat& b) { return a.w * b.w + a.x * b.x + a.y * b.y + a.z * b.z; }

// Rotation angle between two unit quaternions [rad], 0 .. pi.
// 4 * atan2(|a - b|, |a + b|) stays accurate for small angles, where 2 * acos(dot) does not.
inline float QuatAngleRad(const Quat& a, Quat b) {
    if (QuatDot(a, b) < 0.0f) b = {-b.w, -b.x, -b.y, -b.z};
    const float dw = a.w - b.w, dx = a.x - b.x, dy = a.y - b.y, dz = a.z - b.z;
    const float sw = a.w + b.w, sx = a.x + b.x, sy = a.y + b.y, sz = a.z + b.z;
    return 4.0f * std::atan2(std::sqrt(dw * dw + dx * dx + dy * dy + dz * dz),
                             std::sqrt(sw * sw + sx * sx + sy * sy + sz * sz));
}

// Shortest-path SLERP of unit quaternions; t is clamped to 0 .. 1
inline Quat SlerpQuat(const Quat& a, Quat b, float t) {
    t = std::clamp(t, 0.0f, 1.0f);
    float dot = QuatDot(a, b);
    if (dot < 0.0f) {
        dot = -dot;
        b = {-b.w, -b.x, -b.y, -b.z};
    }
    dot = std::min(dot, 1.0f);
    if (dot > 0.9995f) {
        return NormalizeQuat({a.w + t * (b.w - a.w), a.x + t * (b.x - a.x),
                              a.y + t * (b.y - a.y), a.z + t * (b.z - a.z)});
    }
    const float theta0 = std::acos(dot);  // not near 0 here, so acos is accurate enough
    const float sinTheta0 = std::sin(theta0);
    const float s1 = std::sin(theta0 * t) / sinTheta0;
    const float s0 = std::cos(theta0 * t) - dot * s1;
    return NormalizeQuat({s0 * a.w + s1 * b.w, s0 * a.x + s1 * b.x, s0 * a.y + s1 * b.y, s0 * a.z + s1 * b.z});
}

// Signed rotation of the unit quaternion q about the unit axis u (the twist of a swing-twist
// decomposition) [rad], -pi .. pi. Rotation about u counts, rotation about any perpendicular axis does not.
inline float TwistAngleRad(Quat q, const float u[3]) {
    if (q.w < 0.0f) q = {-q.w, -q.x, -q.y, -q.z};
    const float proj = q.x * u[0] + q.y * u[1] + q.z * u[2];
    return 2.0f * std::atan2(proj, q.w);
}

// world_child = world_parent * local_child
inline Bone ComposeBone(const Bone& parent, const Bone& child) {
    const Quat q = NormalizeQuat(parent.orientation);
    const float* v = child.position.v;
    // v' = v + w * t + q.xyz x t, t = 2 * (q.xyz x v)
    const float tx = 2.0f * (q.y * v[2] - q.z * v[1]);
    const float ty = 2.0f * (q.z * v[0] - q.x * v[2]);
    const float tz = 2.0f * (q.x * v[1] - q.y * v[0]);
    Bone out{};
    out.position.v[0] = parent.position.v[0] + v[0] + q.w * tx + (q.y * tz - q.z * ty);
    out.position.v[1] = parent.position.v[1] + v[1] + q.w * ty + (q.z * tx - q.x * tz);
    out.position.v[2] = parent.position.v[2] + v[2] + q.w * tz + (q.x * ty - q.y * tx);
    out.position.v[3] = 1.0f;
    out.orientation = NormalizeQuat(QuatMul(q, NormalizeQuat(child.orientation)));
    return out;
}

inline Bone IdentityBone() {
    Bone b{};
    b.orientation = {1.0f, 0.0f, 0.0f, 0.0f};
    b.position.v[3] = 1.0f;
    return b;
}

// Root-space pose of the pinky for an AuxMode other than Keep (the chain that should reproduce bone 30)
inline Bone ComputePinkyAux(const Bone* bones, uint32_t auxMode) {
    const bool root = (auxMode == AuxMode_RootWrist24 || auxMode == AuxMode_RootWrist25);
    const int last = (auxMode == AuxMode_Wrist25 || auxMode == AuxMode_RootWrist25) ? 25 : 24;
    Bone acc = IdentityBone();
    if (root) acc = ComposeBone(acc, bones[0]);
    acc = ComposeBone(acc, bones[1]);
    for (int b = kPinkyBoneStart; b <= last; ++b) acc = ComposeBone(acc, bones[b]);
    return acc;
}

// -----------------------------------------------------------------------------
// Calibration -> prepared data (off the hook thread)
// -----------------------------------------------------------------------------
// A stored pose is usable when it is finite and its quaternion is roughly unit length
inline bool PoseToBone(const PoseData& p, Bone& out) {
    for (int i = 0; i < 4; ++i) {
        if (!std::isfinite(p.quat[i])) return false;
    }
    for (int i = 0; i < 3; ++i) {
        if (!std::isfinite(p.pos[i])) return false;
    }
    const Quat q{p.quat[0], p.quat[1], p.quat[2], p.quat[3]};
    const float n = std::sqrt(QuatDot(q, q));
    if (n < 0.5f || n > 2.0f) return false;
    out = IdentityBone();
    out.position.v[0] = p.pos[0];
    out.position.v[1] = p.pos[1];
    out.position.v[2] = p.pos[2];
    out.orientation = NormalizeQuat(q);
    return true;
}

// Curl of one joint: signed rotation about the calibrated open -> max axis
struct JointCurl {
    bool used = false;
    float axis[3] = {0.0f, 0.0f, 0.0f};  // unit axis in the joint's open frame
    float spanRad = 0.0f;                // calibrated open -> max angle
    Quat openInv{1.0f, 0.0f, 0.0f, 0.0f};
};

// Curl of one finger from its proximal, middle and distal joints (offsets 1..3: 22..24 / 17..19).
// The metacarpal (offset 0) barely moves, so it is not used.
struct FingerCurl {
    bool valid = false;  // at least one joint has a usable span
    float totalSpanRad = 0.0f;
    JointCurl joints[3];
};

inline JointCurl PrepareJointCurl(const Quat& open, const Quat& max) {
    JointCurl j{};
    j.openInv = QuatConj(open);  // open is unit length
    Quat d = QuatMul(j.openInv, max);
    if (d.w < 0.0f) d = {-d.w, -d.x, -d.y, -d.z};
    const float s = std::sqrt(d.x * d.x + d.y * d.y + d.z * d.z);
    const float span = 2.0f * std::atan2(s, d.w);
    if (!std::isfinite(span) || span < kMinJointSpanRad || s < 1e-6f) return j;
    j.used = true;
    j.spanRad = span;
    j.axis[0] = d.x / s;
    j.axis[1] = d.y / s;
    j.axis[2] = d.z / s;
    return j;
}

inline FingerCurl PrepareFingerCurl(const Bone open[4], const Bone max[4]) {
    FingerCurl f{};
    for (int k = 0; k < 3; ++k) {
        f.joints[k] = PrepareJointCurl(open[k + 1].orientation, max[k + 1].orientation);
        if (f.joints[k].used) f.totalSpanRad += f.joints[k].spanRad;
    }
    f.valid = f.totalSpanRad > 0.0f;
    return f;
}

// t = sum of signed twists / sum of calibrated spans, 0 .. kMaxCurlT. Over-extension (negative) gives 0.
// A finger without a usable span gives 0 (no signal).
inline float EstimateCurl(const Bone* bones, int startBone, const FingerCurl& f) {
    if (!f.valid) return 0.0f;
    float sum = 0.0f;
    for (int k = 0; k < 3; ++k) {
        const JointCurl& j = f.joints[k];
        if (!j.used) continue;
        const Quat rel = QuatMul(j.openInv, NormalizeQuat(bones[startBone + k + 1].orientation));
        sum += TwistAngleRad(rel, j.axis);
    }
    const float t = sum / f.totalSpanRad;
    return std::isfinite(t) ? std::clamp(t, 0.0f, kMaxCurlT) : 0.0f;
}

struct PreparedRange {
    bool valid = false;
    FingerCurl pinky;              // open -> pinkyUserMax
    FingerCurl ring;               // open -> ringFullFist
    Bone pinkyOpen[kPinkyBoneCount] = {};
    Bone pinkyFullFist[kPinkyBoneCount] = {};
};

struct PreparedHand {
    bool enabled = false;          // on, and at least one motion range calibrated
    float lowDeadzone = kDefLowDeadzone;
    float highDeadzone = kDefHighDeadzone;
    float curveGamma = kDefCurveGamma;
    bool hysteresis = false;
    float hystEnter = kDefHystEnter;
    float hystExit = kDefHystExit;
    bool coupling = false;
    float couplingGain = kDefCouplingGain;
    float couplingCutoffHz = kDefCouplingCutoffHz;
    uint32_t couplingMode = Coupling_Max;
    float couplingPinkyWeight = kDefCouplingPinkyWeight;
    uint32_t auxMode = AuxMode_Keep;
    uint32_t reconstructMode = Reconstruct_CurlJoints;
    PreparedRange range[2];
};

// Non-finite -> default, then clamp. lo <= hi must hold.
inline float SanitizeFloat(float v, float def, float lo, float hi) {
    if (!std::isfinite(v)) v = def;
    return std::clamp(v, lo, hi);
}

inline PreparedRange PrepareRange(const MotionRangeCalib& c) {
    PreparedRange r{};
    if (c.valid == 0) return r;
    Bone ringOpen[kRingBoneCount], ringFist[kRingBoneCount], pinkyMax[kPinkyBoneCount];
    for (int i = 0; i < kPinkyBoneCount; ++i) {
        if (!PoseToBone(c.pinkyOpen[i], r.pinkyOpen[i]) || !PoseToBone(c.pinkyUserMax[i], pinkyMax[i]) ||
            !PoseToBone(c.pinkyFullFist[i], r.pinkyFullFist[i]) || !PoseToBone(c.ringOpen[i], ringOpen[i]) ||
            !PoseToBone(c.ringFullFist[i], ringFist[i])) {
            return PreparedRange{};
        }
    }
    r.pinky = PrepareFingerCurl(r.pinkyOpen, pinkyMax);
    r.ring = PrepareFingerCurl(ringOpen, ringFist);
    r.valid = true;  // a pinky without signal (symptom 3) is still valid: the coupling can drive it
    return r;
}

inline PreparedHand PrepareHand(const HandPinkyAssistConfig& c) {
    PreparedHand h{};
    h.lowDeadzone = SanitizeFloat(c.lowDeadzone, kDefLowDeadzone, 0.0f, 0.95f);
    h.highDeadzone = SanitizeFloat(c.highDeadzone, kDefHighDeadzone, h.lowDeadzone + 0.05f, 1.0f);
    h.curveGamma = SanitizeFloat(c.curveGamma, kDefCurveGamma, 0.2f, 5.0f);
    h.hysteresis = c.hysteresisEnabled != 0;
    h.hystEnter = SanitizeFloat(c.hystEnterThreshold, kDefHystEnter, 0.1f, 0.99f);
    h.hystExit = SanitizeFloat(c.hystExitThreshold, kDefHystExit, 0.05f, h.hystEnter - 0.02f);
    h.coupling = c.couplingEnabled != 0;
    h.couplingGain = SanitizeFloat(c.couplingGain, kDefCouplingGain, 0.0f, 1.0f);
    h.couplingCutoffHz = SanitizeFloat(c.couplingLagCutoffHz, kDefCouplingCutoffHz, 0.5f, 60.0f);
    h.couplingMode = c.couplingMode < Coupling_Count ? c.couplingMode : Coupling_Max;
    h.couplingPinkyWeight = SanitizeFloat(c.couplingPinkyWeight, kDefCouplingPinkyWeight, 0.0f, 1.0f);
    h.auxMode = c.auxMode < AuxMode_Count ? c.auxMode : AuxMode_Keep;
    h.reconstructMode = c.reconstructMode < Reconstruct_Count ? c.reconstructMode : Reconstruct_CurlJoints;
    h.range[0] = PrepareRange(c.calib[0]);
    h.range[1] = PrepareRange(c.calib[1]);
    h.enabled = c.enabled != 0 && (h.range[0].valid || h.range[1].valid);
    return h;
}

// -----------------------------------------------------------------------------
// Per-frame stages (exposed for the tests)
// -----------------------------------------------------------------------------
// A: deadzones at both ends of the range, then gamma. Parameters must be sanitized (low + 0.05 <= high).
inline float RemapCurl(float t, float lowDeadzone, float highDeadzone, float gamma) {
    float r = std::clamp((t - lowDeadzone) / (highDeadzone - lowDeadzone), 0.0f, 1.0f);
    if (r > 0.0f && r < 1.0f) r = std::pow(r, gamma);
    return r;
}

// B: Schmitt trigger. Locks to 1.0 at t >= enter, releases at t <= exit.
inline float ApplyHysteresis(float t, float enter, float exit, bool& locked) {
    if (!locked && t >= enter) {
        locked = true;
    } else if (locked && t <= exit) {
        locked = false;
    }
    return locked ? 1.0f : t;
}

struct StreamState {
    bool hystLocked = false;
    bool ringFilterInitialized = false;
    float ringFilteredT = 0.0f;
    void Reset() { *this = StreamState{}; }
};

struct FrameOutput {
    bool applied = false;   // false = the bones were not touched
    float tPinkyRaw = 0.0f;
    float tPinkyOut = 0.0f;
    float tRingRaw = 0.0f;
    bool hystLocked = false;
};

// Applies the pinky assist to bones in place. motionRange: 0 = WithController, 1 = WithoutController.
inline FrameOutput ProcessPinkyAssist(
    Bone bones[kHandBoneCount], const PreparedHand& hand, int motionRange, float dtSec, StreamState& st) {
    FrameOutput out{};
    if (!hand.enabled || motionRange < 0 || motionRange > 1 || !hand.range[motionRange].valid) {
        st.Reset();
        return out;
    }
    // A non-finite frame passes through untouched, and the state starts over (a NaN would otherwise read as
    // a large curl and could trip the hysteresis)
    if (!AllBonesFinite(bones)) {
        st.Reset();
        return out;
    }
    if (!std::isfinite(dtSec) || dtSec <= 0.0f || dtSec > kMaxDt) dtSec = kNominalDt;
    const PreparedRange& pr = hand.range[motionRange];

    // 1. Curl estimates
    const float tPinkyRaw = EstimateCurl(bones, kPinkyBoneStart, pr.pinky);
    const float tRingRaw = std::min(EstimateCurl(bones, kRingBoneStart, pr.ring), 1.0f);
    out.tPinkyRaw = tPinkyRaw;
    out.tRingRaw = tRingRaw;

    // 2. A: remap
    const float tRemapped = RemapCurl(tPinkyRaw, hand.lowDeadzone, hand.highDeadzone, hand.curveGamma);

    // 3. C: ring coupling (its lag filter restarts from the current ring value whenever coupling is turned on)
    float tCoupled = tRemapped;
    if (hand.coupling) {
        if (!st.ringFilterInitialized) {
            st.ringFilteredT = tRingRaw;
            st.ringFilterInitialized = true;
        } else {
            const float alpha = 1.0f - std::exp(-2.0f * kPi * hand.couplingCutoffHz * dtSec);
            st.ringFilteredT += alpha * (tRingRaw - st.ringFilteredT);
        }
        const float tDrive = std::clamp(hand.couplingGain * st.ringFilteredT, 0.0f, 1.0f);
        if (hand.couplingMode == Coupling_Max) {
            tCoupled = std::max(tRemapped, tDrive);
        } else {
            tCoupled = tDrive + hand.couplingPinkyWeight * (tRemapped - tDrive);
        }
    } else {
        st.ringFilterInitialized = false;
    }

    // 4. B: hysteresis
    float tFinal = tCoupled;
    if (hand.hysteresis) {
        tFinal = ApplyHysteresis(tCoupled, hand.hystEnter, hand.hystExit, st.hystLocked);
    } else {
        st.hystLocked = false;
    }
    tFinal = std::clamp(tFinal, 0.0f, 1.0f);
    out.tPinkyOut = tFinal;
    out.hystLocked = st.hystLocked;

    // 5. Rebuild the pinky on the full open -> full fist range
    if (hand.reconstructMode == Reconstruct_FullPose) {
        for (int i = 0; i < kPinkyBoneCount; ++i) {
            Bone& b = bones[kPinkyBoneStart + i];
            for (int k = 0; k < 3; ++k) {
                b.position.v[k] = pr.pinkyOpen[i].position.v[k] +
                                  tFinal * (pr.pinkyFullFist[i].position.v[k] - pr.pinkyOpen[i].position.v[k]);
            }
            b.position.v[3] = 1.0f;
            b.orientation = SlerpQuat(pr.pinkyOpen[i].orientation, pr.pinkyFullFist[i].orientation, tFinal);
        }
    } else {
        for (int i = 1; i < kPinkyBoneCount; ++i) {
            bones[kPinkyBoneStart + i].orientation =
                SlerpQuat(pr.pinkyOpen[i].orientation, pr.pinkyFullFist[i].orientation, tFinal);
        }
    }

    // 6. Aux 30
    if (hand.auxMode != AuxMode_Keep) {
        bones[kPinkyAuxBone] = ComputePinkyAux(bones, hand.auxMode);
    }

    out.applied = true;
    return out;
}

}  // namespace RoyPinkyAssist
