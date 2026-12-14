// File: shared/pinky_assist_shared.hpp
// PINKY_WIP: pinky assist shared-memory contract (not reviewed yet; do not publish).
//
// Shared-memory contract of the pinky assist between the SteamVR driver (C++) and the settings GUI
// (C#, gui/PinkyAssistShared.cs). It is separate from Local\RoyFingerSmootherConfigV1, which is unchanged.
// Layout and size are part of the IPC contract: change both sides and tests/pinky_layout.txt together,
// and bump the memory names.
//
//  - Config    (GUI -> driver): Local\RoyPinkyAssistConfigV1. seqLock: odd = being written, even = stable.
//    guiHeartbeat is outside the seqlock: the GUI increments it about every 500 ms while it is open, and the
//    driver writes telemetry only while it keeps changing.
//  - Telemetry (driver -> GUI): Local\RoyPinkyTelemetryV1. seqLock as above; one writer (the driver, under
//    its state lock).
#pragma once
#include <cstddef>
#include <cstdint>

namespace RoyPinkyAssist {

inline constexpr wchar_t kConfigShmName[] = L"Local\\RoyPinkyAssistConfigV1";
inline constexpr wchar_t kTelemetryShmName[] = L"Local\\RoyPinkyTelemetryV1";
inline constexpr uint32_t kConfigVersion = 1;     // 0 = not initialized yet
inline constexpr uint32_t kTelemetryVersion = 1;

// Bones the pinky assist reads and writes: 21 metacarpal, 22 proximal, 23 middle, 24 distal (25 = tip)
inline constexpr int kPinkyBoneStart = 21;
inline constexpr int kPinkyBoneCount = 4;
// Ring finger (coupling source): 16 metacarpal .. 19 distal
inline constexpr int kRingBoneStart = 16;
inline constexpr int kRingBoneCount = 4;
inline constexpr int kPinkyAuxBone = 30;

// HandPinkyAssistConfig::auxMode: how bone 30 is rebuilt after the pinky is rewritten.
// Chosen from the Phase 0 measurement; Keep (raw bone 30) until then.
enum AuxMode : uint32_t {
    AuxMode_Keep = 0,          // leave the raw bone 30
    AuxMode_Wrist24 = 1,       // 1 -> 21 .. 24
    AuxMode_Wrist25 = 2,       // 1 -> 21 .. 25
    AuxMode_RootWrist24 = 3,   // 0 -> 1 -> 21 .. 24
    AuxMode_RootWrist25 = 4,   // 0 -> 1 -> 21 .. 25
    AuxMode_Count = 5
};

// HandPinkyAssistConfig::reconstructMode: which parts of the pinky are replaced.
// Chosen from the Phase 0 measurement (does vrlink move bone 21 and the positions at all?).
enum ReconstructMode : uint32_t {
    Reconstruct_CurlJoints = 0,  // rotations of 22..24 only; raw bone 21 and raw positions are kept
    Reconstruct_FullPose = 1,    // rotations and positions of 21..24 (the design spec's version)
    Reconstruct_Count = 2
};

// HandPinkyAssistConfig::couplingMode
enum CouplingMode : uint32_t {
    Coupling_Max = 0,     // max(t_pinky, gain * t_ring)
    Coupling_Hybrid = 1,  // lerp(gain * t_ring, t_pinky, pinkyWeight)
    Coupling_Count = 2
};

#pragma pack(push, 4)

// Same layout as vr::VRBoneTransform_t (32 bytes)
struct PoseData {
    float pos[4];   // x, y, z, w (1.0)
    float quat[4];  // w, x, y, z (vr::HmdQuaternionf_t order)
};

// Calibration of one motion range (0 = WithController, 1 = WithoutController)
struct MotionRangeCalib {
    uint32_t valid;                           // 0 = not calibrated (the assist does nothing for this range)
    PoseData pinkyOpen[kPinkyBoneCount];      // relaxed open pinky (21..24)
    PoseData pinkyUserMax[kPinkyBoneCount];   // the user's tightest pinky curl (21..24)
    PoseData pinkyFullFist[kPinkyBoneCount];  // target fully curled pinky (21..24)
    PoseData ringOpen[kRingBoneCount];        // relaxed open ring finger (16..19)
    PoseData ringFullFist[kRingBoneCount];    // ring finger in a fist (16..19)
};

// Settings of one hand
struct HandPinkyAssistConfig {
    uint32_t enabled;             // 0 = off, 1 = on

    // A. range remap
    float lowDeadzone;            // e.g. 0.08: t below this is 0 (capacitive drift at the open end)
    float highDeadzone;           // e.g. 0.70: t above this is 1 (a shallow grip counts as a full one)
    float curveGamma;             // e.g. 1.0 (0.2 .. 5.0; < 1 rises faster)

    // B. hysteresis (Schmitt trigger)
    uint32_t hysteresisEnabled;   // 0 / 1
    float hystEnterThreshold;     // e.g. 0.75: at or above this the output snaps to 1.0
    float hystExitThreshold;      // e.g. 0.55: the snap holds until t falls to this

    // C. ring coupling
    uint32_t couplingEnabled;     // 0 / 1 (when on, RockNRoll can no longer be made)
    float couplingGain;           // e.g. 0.90 (0 .. 1): how far the pinky follows the ring finger
    float couplingLagCutoffHz;    // e.g. 8.0: low-pass cutoff of the ring signal (a natural lag)
    uint32_t couplingMode;        // CouplingMode
    float couplingPinkyWeight;    // Hybrid only: trust in the pinky's own signal (0 .. 1)

    uint32_t auxMode;             // AuxMode
    uint32_t reconstructMode;     // ReconstructMode
    uint32_t reserved[2];

    MotionRangeCalib calib[2];    // [0] = WithController, [1] = WithoutController
};

struct PinkyAssistConfigShm {
    uint32_t seqLock;        // seqlock: odd = being written, even = stable
    uint32_t version;        // kConfigVersion once initialized
    uint32_t guiHeartbeat;   // incremented by the GUI while open (outside the seqlock)
    uint32_t reserved0;
    HandPinkyAssistConfig left;
    HandPinkyAssistConfig right;
};

// Latest values of one stream (driver -> GUI)
struct StreamTelemetry {
    uint32_t updateCounter;              // incremented on every write of this stream
    float tPinkyRaw;                     // pinky curl estimated from the raw bones (before the remap)
    float tPinkyOut;                     // pinky curl after the assist (0 .. 1)
    float tRingRaw;                      // ring curl (0 .. 1)
    uint32_t hystLocked;                 // 0 / 1
    PoseData pinkyRaw[kPinkyBoneCount];  // raw local poses 21..24 (calibration input)
    PoseData ringRaw[kRingBoneCount];    // raw local poses 16..19 (calibration input)
};

struct PinkyTelemetryShm {
    uint32_t seqLock;
    uint32_t version;                    // kTelemetryVersion once initialized
    StreamTelemetry streams[2][2];       // [side: 0 = left, 1 = right][motion range: 0 = With, 1 = Without]
};

#pragma pack(pop)

// The same numbers are listed in tests/pinky_layout.txt, which the C++ and C# tests both check.
static_assert(sizeof(PoseData) == 32, "PoseData size mismatch");
static_assert(offsetof(PoseData, quat) == 16, "PoseData layout mismatch");
static_assert(sizeof(MotionRangeCalib) == 644, "MotionRangeCalib size mismatch");
static_assert(offsetof(MotionRangeCalib, pinkyOpen) == 4, "MotionRangeCalib layout mismatch");
static_assert(offsetof(MotionRangeCalib, ringFullFist) == 516, "MotionRangeCalib layout mismatch");
static_assert(sizeof(HandPinkyAssistConfig) == 1352, "HandPinkyAssistConfig size mismatch");
static_assert(offsetof(HandPinkyAssistConfig, auxMode) == 48, "HandPinkyAssistConfig layout mismatch");
static_assert(offsetof(HandPinkyAssistConfig, calib) == 64, "HandPinkyAssistConfig layout mismatch");
static_assert(sizeof(PinkyAssistConfigShm) == 2720, "PinkyAssistConfigShm size mismatch");
static_assert(offsetof(PinkyAssistConfigShm, left) == 16, "PinkyAssistConfigShm layout mismatch");
static_assert(offsetof(PinkyAssistConfigShm, right) == 1368, "PinkyAssistConfigShm layout mismatch");
static_assert(sizeof(StreamTelemetry) == 276, "StreamTelemetry size mismatch");
static_assert(offsetof(StreamTelemetry, pinkyRaw) == 20, "StreamTelemetry layout mismatch");
static_assert(sizeof(PinkyTelemetryShm) == 1112, "PinkyTelemetryShm size mismatch");
static_assert(offsetof(PinkyTelemetryShm, streams) == 8, "PinkyTelemetryShm layout mismatch");

}  // namespace RoyPinkyAssist
