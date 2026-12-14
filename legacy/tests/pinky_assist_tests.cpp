// File: tests/pinky_assist_tests.cpp
// PINKY_WIP: unit tests of driver/src/pinky_assist.hpp, driver/src/pinky_assist_json.hpp and the layout of
// shared/pinky_assist_shared.hpp. No test framework: each failed check prints a line, the exit code is the
// number of failures (0 = all passed).
#include "pinky_assist.hpp"
#include "pinky_assist_json.hpp"
#include "pinky_assist_shared.hpp"

#include <cstddef>
#include <cstdio>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <limits>
#include <map>
#include <sstream>
#include <string>
#include <tuple>

using namespace RoyPinkyAssist;

namespace {

int g_Failures = 0;
int g_Checks = 0;
const char* g_Test = "";

#define CHECK(cond)                                                                      \
    do {                                                                                 \
        ++g_Checks;                                                                      \
        if (!(cond)) {                                                                   \
            ++g_Failures;                                                                \
            std::printf("FAIL [%s] %s:%d: %s\n", g_Test, __FILE__, __LINE__, #cond);    \
        }                                                                                \
    } while (0)

#define CHECK_NEAR(a, b, eps)                                                                        \
    do {                                                                                             \
        ++g_Checks;                                                                                  \
        const double va_ = static_cast<double>(a), vb_ = static_cast<double>(b);                     \
        if (!(std::fabs(va_ - vb_) <= (eps))) {                                                      \
            ++g_Failures;                                                                            \
            std::printf("FAIL [%s] %s:%d: %s = %.7g, expected %.7g (eps %.3g)\n", g_Test, __FILE__, \
                        __LINE__, #a, va_, vb_, static_cast<double>(eps));                           \
        }                                                                                            \
    } while (0)

constexpr float kNaN = std::numeric_limits<float>::quiet_NaN();
constexpr float kInf = std::numeric_limits<float>::infinity();

Quat AxisAngle(float x, float y, float z, float angle) {
    const float n = std::sqrt(x * x + y * y + z * z);
    const float s = std::sin(angle * 0.5f) / n;
    return {std::cos(angle * 0.5f), x * s, y * s, z * s};
}

Quat RotZ(float a) { return AxisAngle(0, 0, 1, a); }
Quat RotX(float a) { return AxisAngle(1, 0, 0, a); }

PoseData MakePose(const Quat& q, float px = 0, float py = 0, float pz = 0) {
    PoseData p{};
    p.pos[0] = px;
    p.pos[1] = py;
    p.pos[2] = pz;
    p.pos[3] = 1.0f;
    p.quat[0] = q.w;
    p.quat[1] = q.x;
    p.quat[2] = q.y;
    p.quat[3] = q.z;
    return p;
}

// A hand with identity rotations; every bone 1 cm along x from its parent
void MakeHand(Bone bones[kHandBoneCount]) {
    for (int i = 0; i < kHandBoneCount; ++i) {
        bones[i] = IdentityBone();
        bones[i].position.v[0] = 0.01f;
    }
}

// Calibration: open = identity, user max = rotZ(userMax), full fist = rotZ(fullFist) on the curl joints
// (offsets 1..3); the metacarpal keeps identity. Ring: open = identity, fist = rotZ(ringFist).
MotionRangeCalib MakeCalib(float userMax, float fullFist, float ringFist) {
    MotionRangeCalib c{};
    c.valid = 1;
    for (int i = 0; i < 4; ++i) {
        const bool curl = i > 0;
        c.pinkyOpen[i] = MakePose(RotZ(0), 0.01f);
        c.pinkyUserMax[i] = MakePose(RotZ(curl ? userMax : 0), 0.01f);
        c.pinkyFullFist[i] = MakePose(RotZ(curl ? fullFist : 0), 0.02f);
        c.ringOpen[i] = MakePose(RotZ(0), 0.01f);
        c.ringFullFist[i] = MakePose(RotZ(curl ? ringFist : 0), 0.01f);
    }
    return c;
}

HandPinkyAssistConfig MakeEnabledConfig() {
    HandPinkyAssistConfig c = MakeDefaultHandAssistConfig();
    c.enabled = 1;
    c.lowDeadzone = 0.0f;
    c.highDeadzone = 1.0f;
    c.curveGamma = 1.0f;
    c.calib[0] = MakeCalib(0.6f, 1.5f, 1.2f);
    return c;
}

void SetCurl(Bone bones[kHandBoneCount], int start, const Quat& q) {
    for (int k = 1; k <= 3; ++k) bones[start + k].orientation = q;
}

// -----------------------------------------------------------------------------
void TestQuatGuards() {
    g_Test = "quat guards";
    Quat q = NormalizeQuat({kNaN, 0, 0, 0});
    CHECK(q.w == 1.0f && q.x == 0.0f && q.y == 0.0f && q.z == 0.0f);
    q = NormalizeQuat({0, 0, 0, 0});
    CHECK(q.w == 1.0f && q.x == 0.0f);
    q = NormalizeQuat({kInf, 1, 0, 0});
    CHECK(q.w == 1.0f && q.x == 0.0f);
    q = NormalizeQuat({2, 0, 0, 0});
    CHECK_NEAR(q.w, 1.0, 1e-7);

    // atan2 form: accurate for tiny angles, and q / -q are the same rotation
    CHECK_NEAR(QuatAngleRad({1, 0, 0, 0}, RotZ(1e-3f)), 1e-3, 1e-6);
    CHECK_NEAR(QuatAngleRad({1, 0, 0, 0}, RotZ(1e-4f)), 1e-4, 1e-6);
    const Quat a = RotX(0.7f);
    CHECK_NEAR(QuatAngleRad(a, {-a.w, -a.x, -a.y, -a.z}), 0.0, 1e-6);
    CHECK_NEAR(QuatAngleRad(RotZ(0.2f), RotZ(1.0f)), 0.8, 1e-5);

    // SLERP: ends, middle, the shortest path for a sign-flipped end, t clamped
    const Quat s0 = SlerpQuat(RotZ(0.0f), RotZ(1.0f), 0.5f);
    CHECK_NEAR(QuatAngleRad(s0, RotZ(0.5f)), 0.0, 1e-5);
    const Quat b = RotZ(1.0f);
    const Quat s1 = SlerpQuat(RotZ(0.0f), {-b.w, -b.x, -b.y, -b.z}, 0.5f);
    CHECK_NEAR(QuatAngleRad(s1, RotZ(0.5f)), 0.0, 1e-5);
    CHECK_NEAR(QuatAngleRad(SlerpQuat(RotZ(0.0f), RotZ(1.0f), 2.0f), RotZ(1.0f)), 0.0, 1e-5);
    CHECK_NEAR(QuatAngleRad(SlerpQuat(RotZ(0.0f), RotZ(1.0f), kNaN), RotZ(0.0f)), 0.0, 1e-5);
}

void TestTwist() {
    g_Test = "twist";
    const float z[3] = {0, 0, 1};
    CHECK_NEAR(TwistAngleRad(RotZ(0.5f), z), 0.5, 1e-6);
    CHECK_NEAR(TwistAngleRad(RotZ(-0.5f), z), -0.5, 1e-6);
    // a sign-flipped quaternion is the same rotation
    const Quat q = RotZ(0.5f);
    CHECK_NEAR(TwistAngleRad({-q.w, -q.x, -q.y, -q.z}, z), 0.5, 1e-6);
    // rotation about a perpendicular axis (splay / noise) does not count as curl
    CHECK_NEAR(TwistAngleRad(RotX(0.8f), z), 0.0, 1e-6);
    // swing then twist: only the twist is measured
    CHECK_NEAR(TwistAngleRad(QuatMul(RotX(0.3f), RotZ(0.4f)), z), 0.4, 1e-5);
}

void TestCurlEstimate() {
    g_Test = "curl estimate";
    Bone open[4], max[4];
    for (int i = 0; i < 4; ++i) {
        open[i] = IdentityBone();
        max[i] = IdentityBone();
        if (i > 0) max[i].orientation = RotZ(1.0f);
    }
    const FingerCurl f = PrepareFingerCurl(open, max);
    CHECK(f.valid);
    CHECK_NEAR(f.totalSpanRad, 3.0, 1e-5);

    Bone bones[kHandBoneCount];
    MakeHand(bones);
    CHECK_NEAR(EstimateCurl(bones, kPinkyBoneStart, f), 0.0, 1e-6);          // open
    SetCurl(bones, kPinkyBoneStart, RotZ(1.0f));
    CHECK_NEAR(EstimateCurl(bones, kPinkyBoneStart, f), 1.0, 1e-5);          // user max
    SetCurl(bones, kPinkyBoneStart, RotZ(0.5f));
    CHECK_NEAR(EstimateCurl(bones, kPinkyBoneStart, f), 0.5, 1e-5);          // half
    SetCurl(bones, kPinkyBoneStart, RotZ(-0.3f));
    CHECK_NEAR(EstimateCurl(bones, kPinkyBoneStart, f), 0.0, 1e-6);          // over-extension: not a curl
    SetCurl(bones, kPinkyBoneStart, RotX(0.8f));
    CHECK_NEAR(EstimateCurl(bones, kPinkyBoneStart, f), 0.0, 1e-5);          // sideways: not a curl
    SetCurl(bones, kPinkyBoneStart, RotZ(2.0f));
    CHECK_NEAR(EstimateCurl(bones, kPinkyBoneStart, f), kMaxCurlT, 1e-6);    // past the max: clamped
    bones[kPinkyBoneStart + 1].orientation = {kNaN, 0, 0, 0};
    CHECK(std::isfinite(EstimateCurl(bones, kPinkyBoneStart, f)));

    // Joints with a span under 3 degrees are left out; a finger with none has no signal
    Bone tiny[4];
    for (int i = 0; i < 4; ++i) {
        tiny[i] = IdentityBone();
        if (i > 0) tiny[i].orientation = RotZ(2.0f * kPi / 180.0f);
    }
    const FingerCurl none = PrepareFingerCurl(open, tiny);
    CHECK(!none.valid);
    SetCurl(bones, kPinkyBoneStart, RotZ(1.0f));
    CHECK_NEAR(EstimateCurl(bones, kPinkyBoneStart, none), 0.0, 1e-7);

    Bone mixed[4];
    for (int i = 0; i < 4; ++i) mixed[i] = IdentityBone();
    mixed[1].orientation = RotZ(1.0f);                   // usable
    mixed[2].orientation = RotZ(1.0f * kPi / 180.0f);    // under 3 degrees: dropped
    const FingerCurl part = PrepareFingerCurl(open, mixed);
    CHECK(part.valid && part.joints[0].used && !part.joints[1].used && !part.joints[2].used);
    CHECK_NEAR(part.totalSpanRad, 1.0, 1e-5);
}

void TestRemap() {
    g_Test = "remap";
    CHECK_NEAR(RemapCurl(0.05f, 0.08f, 0.70f, 1.0f), 0.0, 1e-7);   // inside the low deadzone
    CHECK_NEAR(RemapCurl(0.08f, 0.08f, 0.70f, 1.0f), 0.0, 1e-7);   // exactly at the low edge
    CHECK_NEAR(RemapCurl(0.70f, 0.08f, 0.70f, 1.0f), 1.0, 1e-6);   // exactly at the high edge
    CHECK_NEAR(RemapCurl(0.90f, 0.08f, 0.70f, 1.0f), 1.0, 1e-7);   // above it
    CHECK_NEAR(RemapCurl(1.40f, 0.08f, 0.70f, 1.0f), 1.0, 1e-7);
    CHECK_NEAR(RemapCurl(0.39f, 0.08f, 0.70f, 1.0f), 0.5, 1e-6);   // middle
    CHECK_NEAR(RemapCurl(0.39f, 0.08f, 0.70f, 2.0f), 0.25, 1e-6);  // gamma
    CHECK_NEAR(RemapCurl(0.39f, 0.08f, 0.70f, 0.5f), std::sqrt(0.5), 1e-6);
}

void TestSanitize() {
    g_Test = "sanitize";
    HandPinkyAssistConfig c = MakeEnabledConfig();
    c.lowDeadzone = 0.5f;
    c.highDeadzone = 0.3f;  // high <= low
    PreparedHand h = PrepareHand(c);
    CHECK_NEAR(h.highDeadzone, 0.55, 1e-6);
    CHECK(h.highDeadzone > h.lowDeadzone);

    c.lowDeadzone = kNaN;
    c.highDeadzone = kInf;
    c.curveGamma = kNaN;
    c.hystEnterThreshold = kNaN;
    c.hystExitThreshold = kNaN;
    c.couplingGain = kNaN;
    c.couplingLagCutoffHz = -kInf;
    c.couplingPinkyWeight = kNaN;
    h = PrepareHand(c);
    CHECK_NEAR(h.lowDeadzone, kDefLowDeadzone, 1e-7);
    CHECK_NEAR(h.highDeadzone, kDefHighDeadzone, 1e-7);
    CHECK_NEAR(h.curveGamma, kDefCurveGamma, 1e-7);
    CHECK_NEAR(h.hystEnter, kDefHystEnter, 1e-7);
    CHECK_NEAR(h.hystExit, kDefHystExit, 1e-7);
    CHECK_NEAR(h.couplingGain, kDefCouplingGain, 1e-7);
    CHECK_NEAR(h.couplingCutoffHz, kDefCouplingCutoffHz, 1e-7);
    CHECK_NEAR(h.couplingPinkyWeight, kDefCouplingPinkyWeight, 1e-7);

    c = MakeEnabledConfig();
    c.hystEnterThreshold = 0.6f;
    c.hystExitThreshold = 0.9f;  // exit >= enter
    c.couplingMode = 77;
    c.auxMode = 99;
    c.reconstructMode = 5;
    h = PrepareHand(c);
    CHECK_NEAR(h.hystExit, 0.58, 1e-6);
    CHECK(h.couplingMode == Coupling_Max);
    CHECK(h.auxMode == AuxMode_Keep);
    CHECK(h.reconstructMode == Reconstruct_CurlJoints);

    // Not calibrated, or unusable calibration poses -> off
    c = MakeEnabledConfig();
    c.calib[0].valid = 0;
    CHECK(!PrepareHand(c).enabled);
    c = MakeEnabledConfig();
    c.calib[0].pinkyFullFist[2].quat[1] = kNaN;
    CHECK(!PrepareHand(c).enabled);
    c = MakeEnabledConfig();
    c.calib[0].ringOpen[0].quat[0] = 0.0f;  // zero-length quaternion
    CHECK(!PrepareHand(c).enabled);
    c = MakeEnabledConfig();
    c.enabled = 0;
    CHECK(!PrepareHand(c).enabled);
}

void TestHysteresis() {
    g_Test = "hysteresis";
    bool locked = false;
    CHECK_NEAR(ApplyHysteresis(0.74f, 0.75f, 0.55f, locked), 0.74, 1e-7);
    CHECK(!locked);
    CHECK_NEAR(ApplyHysteresis(0.75f, 0.75f, 0.55f, locked), 1.0, 1e-7);  // exactly at enter: locks
    CHECK(locked);
    CHECK_NEAR(ApplyHysteresis(0.56f, 0.75f, 0.55f, locked), 1.0, 1e-7);  // still above exit
    CHECK(locked);
    CHECK_NEAR(ApplyHysteresis(0.55f, 0.75f, 0.55f, locked), 0.55, 1e-7); // exactly at exit: releases
    CHECK(!locked);
    CHECK_NEAR(ApplyHysteresis(0.70f, 0.75f, 0.55f, locked), 0.70, 1e-7); // between: stays released
    CHECK(!locked);
}

void TestProcessPassThrough() {
    g_Test = "process pass-through";
    Bone bones[kHandBoneCount], before[kHandBoneCount];
    MakeHand(bones);
    SetCurl(bones, kPinkyBoneStart, RotZ(0.3f));
    std::memcpy(before, bones, sizeof(bones));
    StreamState st;

    // Off
    HandPinkyAssistConfig c = MakeEnabledConfig();
    c.enabled = 0;
    st.hystLocked = true;
    FrameOutput out = ProcessPinkyAssist(bones, PrepareHand(c), 0, kNominalDt, st);
    CHECK(!out.applied);
    CHECK(std::memcmp(bones, before, sizeof(bones)) == 0);
    CHECK(!st.hystLocked);

    // On, but the motion range in use is not calibrated
    c = MakeEnabledConfig();
    out = ProcessPinkyAssist(bones, PrepareHand(c), 1, kNominalDt, st);
    CHECK(!out.applied);
    CHECK(std::memcmp(bones, before, sizeof(bones)) == 0);
    out = ProcessPinkyAssist(bones, PrepareHand(c), 7, kNominalDt, st);
    CHECK(!out.applied);

    // A non-finite bone anywhere: untouched, state reset
    const PreparedHand h = PrepareHand(c);
    bones[3].position.v[1] = kNaN;
    std::memcpy(before, bones, sizeof(bones));
    st.hystLocked = true;
    st.ringFilterInitialized = true;
    out = ProcessPinkyAssist(bones, h, 0, kNominalDt, st);
    CHECK(!out.applied);
    CHECK(std::memcmp(bones, before, sizeof(bones)) == 0);
    CHECK(!st.hystLocked && !st.ringFilterInitialized);
}

void TestProcessRebuild() {
    g_Test = "process rebuild";
    HandPinkyAssistConfig c = MakeEnabledConfig();  // user max 0.6 rad, full fist 1.5 rad per joint
    PreparedHand h = PrepareHand(c);
    CHECK(h.enabled);
    StreamState st;

    Bone bones[kHandBoneCount];
    MakeHand(bones);
    bones[kPinkyBoneStart].orientation = RotX(0.05f);  // live metacarpal
    bones[kPinkyBoneStart + 2].position.v[1] = 0.003f;   // live position
    SetCurl(bones, kPinkyBoneStart, RotZ(0.6f));         // the user's tightest curl
    const Bone aux30 = bones[kPinkyAuxBone];
    FrameOutput out = ProcessPinkyAssist(bones, h, 0, kNominalDt, st);
    CHECK(out.applied);
    CHECK_NEAR(out.tPinkyRaw, 1.0, 1e-5);
    CHECK_NEAR(out.tPinkyOut, 1.0, 1e-5);
    for (int k = 1; k <= 3; ++k) {
        CHECK_NEAR(QuatAngleRad(bones[kPinkyBoneStart + k].orientation, RotZ(1.5f)), 0.0, 1e-4);
    }
    // CurlJoints keeps the live metacarpal and positions; AuxMode Keep keeps bone 30
    CHECK_NEAR(QuatAngleRad(bones[kPinkyBoneStart].orientation, RotX(0.05f)), 0.0, 1e-6);
    CHECK_NEAR(bones[kPinkyBoneStart + 2].position.v[1], 0.003, 1e-7);
    CHECK(std::memcmp(&bones[kPinkyAuxBone], &aux30, sizeof(Bone)) == 0);

    // Half of the user's range -> half of the full range
    MakeHand(bones);
    SetCurl(bones, kPinkyBoneStart, RotZ(0.3f));
    out = ProcessPinkyAssist(bones, h, 0, kNominalDt, st);
    CHECK_NEAR(out.tPinkyOut, 0.5, 1e-4);
    CHECK_NEAR(QuatAngleRad(bones[kPinkyBoneStart + 1].orientation, RotZ(0.75f)), 0.0, 1e-4);

    // Over-extended pinky: open pose, not a curl
    MakeHand(bones);
    SetCurl(bones, kPinkyBoneStart, RotZ(-0.4f));
    out = ProcessPinkyAssist(bones, h, 0, kNominalDt, st);
    CHECK_NEAR(out.tPinkyOut, 0.0, 1e-6);

    // FullPose replaces the metacarpal and the positions too
    c.reconstructMode = Reconstruct_FullPose;
    h = PrepareHand(c);
    MakeHand(bones);
    bones[kPinkyBoneStart].orientation = RotX(0.05f);
    SetCurl(bones, kPinkyBoneStart, RotZ(0.6f));
    ProcessPinkyAssist(bones, h, 0, kNominalDt, st);
    CHECK_NEAR(QuatAngleRad(bones[kPinkyBoneStart].orientation, RotZ(0.0f)), 0.0, 1e-5);
    CHECK_NEAR(bones[kPinkyBoneStart + 1].position.v[0], 0.02, 1e-6);  // the full fist pose's position
}

void TestAux() {
    g_Test = "aux fk";
    Bone bones[kHandBoneCount];
    MakeHand(bones);  // identity rotations, 1 cm along x per bone
    bones[0].position.v[0] = 0.5f;
    bones[1].position.v[0] = 0.0f;
    bones[1].position.v[2] = 0.1f;
    // 1 -> 21..24: wrist (0, 0, 0.1) + 4 * 1 cm along x
    Bone a = ComputePinkyAux(bones, AuxMode_Wrist24);
    CHECK_NEAR(a.position.v[0], 0.04, 1e-6);
    CHECK_NEAR(a.position.v[2], 0.1, 1e-6);
    a = ComputePinkyAux(bones, AuxMode_Wrist25);
    CHECK_NEAR(a.position.v[0], 0.05, 1e-6);
    a = ComputePinkyAux(bones, AuxMode_RootWrist24);
    CHECK_NEAR(a.position.v[0], 0.54, 1e-6);
    a = ComputePinkyAux(bones, AuxMode_RootWrist25);
    CHECK_NEAR(a.position.v[0], 0.55, 1e-6);

    // Rotation is carried along the chain: a 90 degree wrist turn about z maps x onto y
    bones[1].orientation = RotZ(kPi / 2);
    a = ComputePinkyAux(bones, AuxMode_Wrist24);
    CHECK_NEAR(a.position.v[0], 0.0, 1e-6);
    CHECK_NEAR(a.position.v[1], 0.04, 1e-6);
    CHECK_NEAR(QuatAngleRad(a.orientation, RotZ(kPi / 2)), 0.0, 1e-5);

    // Process rebuilds bone 30 from the rewritten pinky
    HandPinkyAssistConfig c = MakeEnabledConfig();
    c.auxMode = AuxMode_Wrist24;
    const PreparedHand h = PrepareHand(c);
    StreamState st;
    MakeHand(bones);
    SetCurl(bones, kPinkyBoneStart, RotZ(0.6f));
    ProcessPinkyAssist(bones, h, 0, kNominalDt, st);
    const Bone expect = ComputePinkyAux(bones, AuxMode_Wrist24);
    CHECK(std::memcmp(&bones[kPinkyAuxBone], &expect, sizeof(Bone)) == 0);
}

void TestCouplingAndDt() {
    g_Test = "coupling / dt";
    HandPinkyAssistConfig c = MakeEnabledConfig();  // ring fist 1.2 rad per joint
    c.couplingEnabled = 1;
    c.couplingGain = 1.0f;
    c.couplingLagCutoffHz = 8.0f;
    PreparedHand h = PrepareHand(c);
    StreamState st;
    Bone bones[kHandBoneCount];

    // Pinky open, ring fully curled: Max mode drives the pinky from the ring (first frame: no lag)
    MakeHand(bones);
    SetCurl(bones, kRingBoneStart, RotZ(1.2f));
    FrameOutput out = ProcessPinkyAssist(bones, h, 0, kNominalDt, st);
    CHECK_NEAR(out.tRingRaw, 1.0, 1e-5);
    CHECK_NEAR(out.tPinkyOut, 1.0, 1e-5);

    // Ring opens: the pinky follows with the low-pass lag (between 0 and the previous value)
    MakeHand(bones);
    out = ProcessPinkyAssist(bones, h, 0, kNominalDt, st);
    CHECK(out.tPinkyOut > 0.0f && out.tPinkyOut < 1.0f);

    // Coupling off for a while, then on again: the lag filter restarts at the current ring value, not at
    // a stale one (no momentary opening)
    c.couplingEnabled = 0;
    const PreparedHand off = PrepareHand(c);
    for (int i = 0; i < 5; ++i) ProcessPinkyAssist(bones, off, 0, kNominalDt, st);
    CHECK(!st.ringFilterInitialized);
    MakeHand(bones);
    SetCurl(bones, kRingBoneStart, RotZ(1.2f));
    out = ProcessPinkyAssist(bones, h, 0, kNominalDt, st);
    CHECK_NEAR(out.tPinkyOut, 1.0, 1e-5);

    // Hybrid: weight 0 = ring only, weight 1 = pinky only
    c.couplingEnabled = 1;
    c.couplingMode = Coupling_Hybrid;
    c.couplingPinkyWeight = 1.0f;
    h = PrepareHand(c);
    st.Reset();
    MakeHand(bones);
    SetCurl(bones, kRingBoneStart, RotZ(1.2f));
    out = ProcessPinkyAssist(bones, h, 0, kNominalDt, st);
    CHECK_NEAR(out.tPinkyOut, 0.0, 1e-5);
    c.couplingPinkyWeight = 0.0f;
    h = PrepareHand(c);
    st.Reset();
    out = ProcessPinkyAssist(bones, h, 0, kNominalDt, st);
    CHECK_NEAR(out.tPinkyOut, 1.0, 1e-5);

    // Bad dt never makes a NaN
    c.couplingMode = Coupling_Max;
    h = PrepareHand(c);
    const float dts[] = {0.0f, -1.0f, kNaN, kInf, 5.0f};
    for (float dt : dts) {
        MakeHand(bones);
        SetCurl(bones, kRingBoneStart, RotZ(0.6f));
        out = ProcessPinkyAssist(bones, h, 0, dt, st);
        CHECK(std::isfinite(out.tPinkyOut));
        CHECK(AllBonesFinite(bones));
    }

    // Hysteresis inside the pipeline
    c = MakeEnabledConfig();
    c.hysteresisEnabled = 1;
    h = PrepareHand(c);
    st.Reset();
    MakeHand(bones);
    SetCurl(bones, kPinkyBoneStart, RotZ(0.6f * 0.8f));  // t = 0.8 >= 0.75
    out = ProcessPinkyAssist(bones, h, 0, kNominalDt, st);
    CHECK(out.hystLocked);
    CHECK_NEAR(out.tPinkyOut, 1.0, 1e-6);
    MakeHand(bones);
    SetCurl(bones, kPinkyBoneStart, RotZ(0.6f * 0.6f));  // t = 0.6 > 0.55: stays
    out = ProcessPinkyAssist(bones, h, 0, kNominalDt, st);
    CHECK(out.hystLocked);
    MakeHand(bones);
    SetCurl(bones, kPinkyBoneStart, RotZ(0.6f * 0.5f));  // t = 0.5: released
    out = ProcessPinkyAssist(bones, h, 0, kNominalDt, st);
    CHECK(!out.hystLocked);
    CHECK_NEAR(out.tPinkyOut, 0.5, 1e-4);
}

void TestJson() {
    g_Test = "json";
    // An empty object (or a file without the pinky assist) -> off, uncalibrated
    PinkyAssistSettings s = MakeDefaultSettings();
    CHECK(ParseSettingsJson(nlohmann::json::object(), s));
    CHECK(s.left.enabled == 0 && s.right.enabled == 0);
    CHECK(s.left.calib[0].valid == 0 && s.left.calib[1].valid == 0);
    CHECK(!PrepareHand(s.left).enabled);
    CHECK(!ParseSettingsJson(nlohmann::json::array(), s));

    // Round trip
    PinkyAssistSettings in = MakeDefaultSettings();
    in.left = MakeEnabledConfig();
    in.left.hysteresisEnabled = 1;
    in.left.couplingMode = Coupling_Hybrid;
    in.left.auxMode = AuxMode_RootWrist25;
    in.left.reconstructMode = Reconstruct_FullPose;
    in.right.calib[1] = MakeCalib(0.4f, 1.4f, 1.1f);
    const std::string text = SettingsToJson(in).dump(2);
    PinkyAssistSettings outS = MakeDefaultSettings();
    CHECK(ParseSettingsJson(nlohmann::json::parse(text), outS));
    CHECK(outS.left.enabled == 1 && outS.left.hysteresisEnabled == 1);
    CHECK(outS.left.couplingMode == Coupling_Hybrid);
    CHECK(outS.left.auxMode == AuxMode_RootWrist25);
    CHECK(outS.left.reconstructMode == Reconstruct_FullPose);
    CHECK(outS.left.calib[0].valid == 1 && outS.left.calib[1].valid == 0);
    CHECK(outS.right.enabled == 0 && outS.right.calib[0].valid == 0 && outS.right.calib[1].valid == 1);
    CHECK_NEAR(outS.left.calib[0].pinkyFullFist[2].quat[3], in.left.calib[0].pinkyFullFist[2].quat[3], 1e-6);
    CHECK_NEAR(outS.right.calib[1].pinkyUserMax[1].quat[0], in.right.calib[1].pinkyUserMax[1].quat[0], 1e-6);
    CHECK(PrepareHand(outS.left).enabled);

    // Bad values keep the defaults
    nlohmann::json j = nlohmann::json::parse(text);
    j["left"]["lowDeadzone"] = std::numeric_limits<double>::infinity();
    j["left"]["highDeadzone"] = "0.5";
    j["left"]["enabled"] = 1;  // not a boolean
    j["left"]["auxMode"] = "fk24";  // unknown name
    s = MakeDefaultSettings();
    ParseSettingsJson(j, s);
    CHECK_NEAR(s.left.lowDeadzone, 0.08, 1e-7);
    CHECK_NEAR(s.left.highDeadzone, 0.70, 1e-7);
    CHECK(s.left.enabled == 0);
    CHECK(s.left.auxMode == AuxMode_Keep);

    // A range with one pose set missing or broken stays uncalibrated
    j = nlohmann::json::parse(text);
    j["left"]["calib"]["withController"].erase("ringFullFist");
    s = MakeDefaultSettings();
    ParseSettingsJson(j, s);
    CHECK(s.left.calib[0].valid == 0);
    j = nlohmann::json::parse(text);
    j["left"]["calib"]["withController"]["pinkyOpen"][1]["quat"] = {0, 0, 0, 0};
    s = MakeDefaultSettings();
    ParseSettingsJson(j, s);
    CHECK(s.left.calib[0].valid == 0);
    j = nlohmann::json::parse(text);
    j["left"]["calib"]["withController"]["pinkyOpen"].erase(3);
    s = MakeDefaultSettings();
    ParseSettingsJson(j, s);
    CHECK(s.left.calib[0].valid == 0);

    // Files: missing / malformed -> defaults and false; valid -> true
    const auto dir = std::filesystem::temp_directory_path() / "pinky_assist_tests";
    std::error_code ec;
    std::filesystem::create_directories(dir, ec);
    const auto missing = dir / "missing.json";
    std::filesystem::remove(missing, ec);
    s.left.enabled = 1;
    CHECK(!LoadSettingsFile(missing, s));
    CHECK(s.left.enabled == 0);
    const auto bad = dir / "bad.json";
    { std::ofstream(bad) << "{ \"left\": { \"enabled\": tru"; }
    s.left.enabled = 1;
    CHECK(!LoadSettingsFile(bad, s));
    CHECK(s.left.enabled == 0);
    const auto good = dir / "good.json";
    { std::ofstream(good) << text; }
    CHECK(LoadSettingsFile(good, s));
    CHECK(s.left.enabled == 1 && s.left.calib[0].valid == 1);
    std::filesystem::remove_all(dir, ec);
}

// Every line of tests/pinky_layout.txt must match the C++ structs, and every field listed here must be in it
void TestLayout() {
    g_Test = "layout";
    using Key = std::pair<std::string, std::string>;
    std::map<Key, size_t> actual;
#define LAYOUT_SIZE(S) actual[{#S, "@size"}] = sizeof(S)
#define LAYOUT_FIELD(S, f) actual[{#S, #f}] = offsetof(S, f)
    LAYOUT_SIZE(PoseData);
    LAYOUT_FIELD(PoseData, pos);
    LAYOUT_FIELD(PoseData, quat);
    LAYOUT_SIZE(MotionRangeCalib);
    LAYOUT_FIELD(MotionRangeCalib, valid);
    LAYOUT_FIELD(MotionRangeCalib, pinkyOpen);
    LAYOUT_FIELD(MotionRangeCalib, pinkyUserMax);
    LAYOUT_FIELD(MotionRangeCalib, pinkyFullFist);
    LAYOUT_FIELD(MotionRangeCalib, ringOpen);
    LAYOUT_FIELD(MotionRangeCalib, ringFullFist);
    LAYOUT_SIZE(HandPinkyAssistConfig);
    LAYOUT_FIELD(HandPinkyAssistConfig, enabled);
    LAYOUT_FIELD(HandPinkyAssistConfig, lowDeadzone);
    LAYOUT_FIELD(HandPinkyAssistConfig, highDeadzone);
    LAYOUT_FIELD(HandPinkyAssistConfig, curveGamma);
    LAYOUT_FIELD(HandPinkyAssistConfig, hysteresisEnabled);
    LAYOUT_FIELD(HandPinkyAssistConfig, hystEnterThreshold);
    LAYOUT_FIELD(HandPinkyAssistConfig, hystExitThreshold);
    LAYOUT_FIELD(HandPinkyAssistConfig, couplingEnabled);
    LAYOUT_FIELD(HandPinkyAssistConfig, couplingGain);
    LAYOUT_FIELD(HandPinkyAssistConfig, couplingLagCutoffHz);
    LAYOUT_FIELD(HandPinkyAssistConfig, couplingMode);
    LAYOUT_FIELD(HandPinkyAssistConfig, couplingPinkyWeight);
    LAYOUT_FIELD(HandPinkyAssistConfig, auxMode);
    LAYOUT_FIELD(HandPinkyAssistConfig, reconstructMode);
    LAYOUT_FIELD(HandPinkyAssistConfig, reserved);
    LAYOUT_FIELD(HandPinkyAssistConfig, calib);
    LAYOUT_SIZE(PinkyAssistConfigShm);
    LAYOUT_FIELD(PinkyAssistConfigShm, seqLock);
    LAYOUT_FIELD(PinkyAssistConfigShm, version);
    LAYOUT_FIELD(PinkyAssistConfigShm, guiHeartbeat);
    LAYOUT_FIELD(PinkyAssistConfigShm, reserved0);
    LAYOUT_FIELD(PinkyAssistConfigShm, left);
    LAYOUT_FIELD(PinkyAssistConfigShm, right);
    LAYOUT_SIZE(StreamTelemetry);
    LAYOUT_FIELD(StreamTelemetry, updateCounter);
    LAYOUT_FIELD(StreamTelemetry, tPinkyRaw);
    LAYOUT_FIELD(StreamTelemetry, tPinkyOut);
    LAYOUT_FIELD(StreamTelemetry, tRingRaw);
    LAYOUT_FIELD(StreamTelemetry, hystLocked);
    LAYOUT_FIELD(StreamTelemetry, pinkyRaw);
    LAYOUT_FIELD(StreamTelemetry, ringRaw);
    LAYOUT_SIZE(PinkyTelemetryShm);
    LAYOUT_FIELD(PinkyTelemetryShm, seqLock);
    LAYOUT_FIELD(PinkyTelemetryShm, version);
    LAYOUT_FIELD(PinkyTelemetryShm, streams);
#undef LAYOUT_SIZE
#undef LAYOUT_FIELD

    std::ifstream ifs(PINKY_LAYOUT_FILE);
    CHECK(ifs.is_open());
    std::map<Key, size_t> expected;
    std::string line;
    while (std::getline(ifs, line)) {
        if (line.empty() || line[0] == '#') continue;
        std::istringstream ls(line);
        std::string s, f;
        size_t v = 0;
        if (!(ls >> s >> f >> v)) {
            std::printf("FAIL [layout] unreadable line: %s\n", line.c_str());
            ++g_Failures;
            continue;
        }
        expected[{s, f}] = v;
    }
    for (const auto& [key, value] : expected) {
        auto it = actual.find(key);
        ++g_Checks;
        if (it == actual.end()) {
            ++g_Failures;
            std::printf("FAIL [layout] %s %s is in the layout file but not checked here\n", key.first.c_str(), key.second.c_str());
        } else if (it->second != value) {
            ++g_Failures;
            std::printf("FAIL [layout] %s %s = %zu, layout file says %zu\n", key.first.c_str(), key.second.c_str(), it->second, value);
        }
    }
    for (const auto& [key, value] : actual) {
        ++g_Checks;
        if (expected.find(key) == expected.end()) {
            ++g_Failures;
            std::printf("FAIL [layout] %s %s (%zu) is missing from the layout file\n", key.first.c_str(), key.second.c_str(), value);
        }
    }
}

}  // namespace

int main() {
    TestQuatGuards();
    TestTwist();
    TestCurlEstimate();
    TestRemap();
    TestSanitize();
    TestHysteresis();
    TestProcessPassThrough();
    TestProcessRebuild();
    TestAux();
    TestCouplingAndDt();
    TestJson();
    TestLayout();
    std::printf("%d checks, %d failures\n", g_Checks, g_Failures);
    return g_Failures;
}
