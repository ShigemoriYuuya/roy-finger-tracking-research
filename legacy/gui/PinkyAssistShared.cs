// File: gui/PinkyAssistShared.cs
// PINKY_WIP: pinky assist shared-memory contract (not reviewed yet; do not publish).
//
// Blittable structs with exactly the layout of shared/pinky_assist_shared.hpp (#pragma pack(push, 4)).
// C++ arrays are written as inline structs with one field per element (no unsafe code needed), so the
// structs stay blittable and can be written with MemoryMappedViewAccessor.Write(ref).
// tests/pinky_layout.txt lists every size and offset; tests/gui_layout_tests checks them.
using System;
using System.Runtime.InteropServices;

namespace FingerSmootherGui;

public static class PinkyAssistConstants
{
    public const string ConfigMemoryName = "Local\\RoyPinkyAssistConfigV1";
    public const string TelemetryMemoryName = "Local\\RoyPinkyTelemetryV1";
    public const uint ConfigVersion = 1;
    public const uint TelemetryVersion = 1;
    public const int ConfigSize = 2720;
    public const int TelemetrySize = 1112;
    public const int ConfigSeqLockOffset = 0;
    public const int ConfigHeartbeatOffset = 8;
    public const int TelemetrySeqLockOffset = 0;

    public const int PinkyBoneStart = 21;
    public const int RingBoneStart = 16;
    public const int BoneCount = 4;
}

public enum PinkyAuxMode : uint
{
    Keep = 0,
    Wrist24 = 1,
    Wrist25 = 2,
    RootWrist24 = 3,
    RootWrist25 = 4,
}

public enum PinkyReconstructMode : uint
{
    CurlJoints = 0,
    FullPose = 1,
}

public enum PinkyCouplingMode : uint
{
    Max = 0,
    Hybrid = 1,
}

/// <summary>float[4] of the C++ side</summary>
[StructLayout(LayoutKind.Sequential, Pack = 4)]
public struct Float4
{
    public float V0;
    public float V1;
    public float V2;
    public float V3;

    public float this[int index]
    {
        readonly get => index switch
        {
            0 => V0, 1 => V1, 2 => V2, 3 => V3,
            _ => throw new ArgumentOutOfRangeException(nameof(index)),
        };
        set
        {
            switch (index)
            {
                case 0: V0 = value; break;
                case 1: V1 = value; break;
                case 2: V2 = value; break;
                case 3: V3 = value; break;
                default: throw new ArgumentOutOfRangeException(nameof(index));
            }
        }
    }
}

/// <summary>uint32_t[2] of the C++ side</summary>
[StructLayout(LayoutKind.Sequential, Pack = 4)]
public struct UInt2
{
    public uint V0;
    public uint V1;
}

[StructLayout(LayoutKind.Sequential, Pack = 4)]
public struct PoseData
{
    public Float4 Pos;   // x, y, z, w
    public Float4 Quat;  // w, x, y, z
}

/// <summary>PoseData[4] of the C++ side</summary>
[StructLayout(LayoutKind.Sequential, Pack = 4)]
public struct PoseData4
{
    public PoseData P0;
    public PoseData P1;
    public PoseData P2;
    public PoseData P3;

    public PoseData this[int index]
    {
        readonly get => index switch
        {
            0 => P0, 1 => P1, 2 => P2, 3 => P3,
            _ => throw new ArgumentOutOfRangeException(nameof(index)),
        };
        set
        {
            switch (index)
            {
                case 0: P0 = value; break;
                case 1: P1 = value; break;
                case 2: P2 = value; break;
                case 3: P3 = value; break;
                default: throw new ArgumentOutOfRangeException(nameof(index));
            }
        }
    }
}

[StructLayout(LayoutKind.Sequential, Pack = 4)]
public struct MotionRangeCalib
{
    public uint Valid;
    public PoseData4 PinkyOpen;
    public PoseData4 PinkyUserMax;
    public PoseData4 PinkyFullFist;
    public PoseData4 RingOpen;
    public PoseData4 RingFullFist;
}

/// <summary>MotionRangeCalib[2] of the C++ side: [0] = WithController, [1] = WithoutController</summary>
[StructLayout(LayoutKind.Sequential, Pack = 4)]
public struct MotionRangeCalib2
{
    public MotionRangeCalib WithController;
    public MotionRangeCalib WithoutController;

    public MotionRangeCalib this[int range]
    {
        readonly get => range switch
        {
            0 => WithController, 1 => WithoutController,
            _ => throw new ArgumentOutOfRangeException(nameof(range)),
        };
        set
        {
            if (range == 0) WithController = value;
            else if (range == 1) WithoutController = value;
            else throw new ArgumentOutOfRangeException(nameof(range));
        }
    }
}

[StructLayout(LayoutKind.Sequential, Pack = 4)]
public struct HandPinkyAssistConfig
{
    public uint Enabled;
    public float LowDeadzone;
    public float HighDeadzone;
    public float CurveGamma;
    public uint HysteresisEnabled;
    public float HystEnterThreshold;
    public float HystExitThreshold;
    public uint CouplingEnabled;
    public float CouplingGain;
    public float CouplingLagCutoffHz;
    public uint CouplingMode;
    public float CouplingPinkyWeight;
    public uint AuxMode;
    public uint ReconstructMode;
    public UInt2 Reserved;
    public MotionRangeCalib2 Calib;
}

[StructLayout(LayoutKind.Sequential, Pack = 4)]
public struct PinkyAssistConfigShm
{
    public uint SeqLock;
    public uint Version;
    public uint GuiHeartbeat;
    public uint Reserved0;
    public HandPinkyAssistConfig Left;
    public HandPinkyAssistConfig Right;
}

[StructLayout(LayoutKind.Sequential, Pack = 4)]
public struct StreamTelemetry
{
    public uint UpdateCounter;
    public float TPinkyRaw;
    public float TPinkyOut;
    public float TRingRaw;
    public uint HystLocked;
    public PoseData4 PinkyRaw;
    public PoseData4 RingRaw;
}

/// <summary>StreamTelemetry[2][2] of the C++ side: [side][motion range]</summary>
[StructLayout(LayoutKind.Sequential, Pack = 4)]
public struct StreamTelemetry2x2
{
    public StreamTelemetry LeftWithController;
    public StreamTelemetry LeftWithoutController;
    public StreamTelemetry RightWithController;
    public StreamTelemetry RightWithoutController;

    public readonly StreamTelemetry Get(int side, int range) => (side, range) switch
    {
        (0, 0) => LeftWithController,
        (0, 1) => LeftWithoutController,
        (1, 0) => RightWithController,
        (1, 1) => RightWithoutController,
        _ => throw new ArgumentOutOfRangeException(nameof(side)),
    };
}

[StructLayout(LayoutKind.Sequential, Pack = 4)]
public struct PinkyTelemetryShm
{
    public uint SeqLock;
    public uint Version;
    public StreamTelemetry2x2 Streams;
}
