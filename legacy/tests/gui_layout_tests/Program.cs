// PINKY_WIP: checks the C# shared-memory structs (gui/PinkyAssistShared.cs) against tests/pinky_layout.txt,
// the same file tests/pinky_assist_tests.cpp checks the C++ structs against. Exit code = number of failures.
using System;
using System.Collections.Generic;
using System.IO;
using System.IO.MemoryMappedFiles;
using System.Linq;
using System.Reflection;
using System.Runtime.CompilerServices;
using System.Runtime.InteropServices;
using FingerSmootherGui;

namespace GuiLayoutTests;

internal static class Program
{
    private static int s_failures;
    private static int s_checks;

    private static void Check(bool ok, string what)
    {
        s_checks++;
        if (!ok)
        {
            s_failures++;
            Console.WriteLine($"FAIL {what}");
        }
    }

    private static readonly Dictionary<string, Type> Types = new()
    {
        ["PoseData"] = typeof(PoseData),
        ["MotionRangeCalib"] = typeof(MotionRangeCalib),
        ["HandPinkyAssistConfig"] = typeof(HandPinkyAssistConfig),
        ["PinkyAssistConfigShm"] = typeof(PinkyAssistConfigShm),
        ["StreamTelemetry"] = typeof(StreamTelemetry),
        ["PinkyTelemetryShm"] = typeof(PinkyTelemetryShm),
    };

    private static int Main()
    {
        CheckLayoutFile();
        CheckHelpers();
        CheckThroughSharedMemory();
        Console.WriteLine($"{s_checks} checks, {s_failures} failures");
        return s_failures;
    }

    private static void CheckLayoutFile()
    {
        string path = Path.Combine(AppContext.BaseDirectory, "pinky_layout.txt");
        var listed = new HashSet<(string, string)>();
        foreach (string raw in File.ReadAllLines(path))
        {
            string line = raw.Trim();
            if (line.Length == 0 || line.StartsWith('#')) continue;
            string[] parts = line.Split(' ', StringSplitOptions.RemoveEmptyEntries);
            if (parts.Length != 3 || !int.TryParse(parts[2], out int expected))
            {
                Check(false, $"unreadable layout line: {line}");
                continue;
            }
            string structName = parts[0], field = parts[1];
            listed.Add((structName, field));
            if (!Types.TryGetValue(structName, out Type? type))
            {
                Check(false, $"{structName}: no C# struct of that name");
                continue;
            }
            if (field == "@size")
            {
                int marshal = Marshal.SizeOf(type);
                int managed = (int)typeof(Unsafe).GetMethod(nameof(Unsafe.SizeOf))!.MakeGenericMethod(type).Invoke(null, null)!;
                Check(marshal == expected, $"{structName} Marshal.SizeOf = {marshal}, layout file says {expected}");
                Check(managed == expected, $"{structName} Unsafe.SizeOf = {managed}, layout file says {expected} (not blittable?)");
                continue;
            }
            string csField = char.ToUpperInvariant(field[0]) + field.Substring(1);
            if (type.GetField(csField, BindingFlags.Public | BindingFlags.Instance) == null)
            {
                Check(false, $"{structName}.{csField}: no such C# field");
                continue;
            }
            int offset = (int)Marshal.OffsetOf(type, csField);
            Check(offset == expected, $"{structName}.{csField} offset = {offset}, layout file says {expected}");
        }

        // Every public C# field of these structs must be in the layout file
        foreach (var (name, type) in Types)
        {
            Check(listed.Contains((name, "@size")), $"{name} @size is missing from the layout file");
            foreach (FieldInfo f in type.GetFields(BindingFlags.Public | BindingFlags.Instance))
            {
                string cppName = char.ToLowerInvariant(f.Name[0]) + f.Name.Substring(1);
                Check(listed.Contains((name, cppName)), $"{name}.{f.Name} is missing from the layout file");
            }
        }
    }

    // Inline "array" structs that stand in for C++ arrays
    private static void CheckHelpers()
    {
        Check(Marshal.SizeOf<PoseData4>() == 4 * 32, "PoseData4 size");
        Check(Marshal.SizeOf<MotionRangeCalib2>() == 2 * 644, "MotionRangeCalib2 size");
        Check(Marshal.SizeOf<StreamTelemetry2x2>() == 4 * 276, "StreamTelemetry2x2 size");
        Check((int)Marshal.OffsetOf<StreamTelemetry2x2>(nameof(StreamTelemetry2x2.RightWithoutController)) == 3 * 276,
              "StreamTelemetry2x2 [1][1] offset");

        var p4 = new PoseData4();
        var pose = new PoseData();
        pose.Quat.V0 = 0.5f;
        p4[2] = pose;
        PoseData viaIndexer = p4[2];
        Check(p4.P2.Quat.V0 == 0.5f && viaIndexer.Quat[0] == 0.5f, "PoseData4 indexer");
        Check(Marshal.SizeOf<Float4>() == 16 && Marshal.SizeOf<UInt2>() == 8, "Float4 / UInt2 size");
        Check(PinkyAssistConstants.ConfigSize == Marshal.SizeOf<PinkyAssistConfigShm>(), "ConfigSize constant");
        Check(PinkyAssistConstants.TelemetrySize == Marshal.SizeOf<PinkyTelemetryShm>(), "TelemetrySize constant");
        Check((int)Marshal.OffsetOf<PinkyAssistConfigShm>(nameof(PinkyAssistConfigShm.GuiHeartbeat)) ==
              PinkyAssistConstants.ConfigHeartbeatOffset, "ConfigHeartbeatOffset constant");
    }

    // Write a struct the way the GUI will (MemoryMappedViewAccessor.Write(ref)) and read a deeply nested
    // value back at the byte offset the C++ layout gives it
    private static void CheckThroughSharedMemory()
    {
        using var mmf = MemoryMappedFile.CreateNew(null, PinkyAssistConstants.ConfigSize);
        using var acc = mmf.CreateViewAccessor(0, PinkyAssistConstants.ConfigSize);
        var shm = new PinkyAssistConfigShm { Version = PinkyAssistConstants.ConfigVersion, GuiHeartbeat = 7 };
        var calib = shm.Left.Calib.WithoutController;
        var fist = calib.RingFullFist;
        var p3 = fist.P3;
        p3.Quat.V3 = 42.0f;
        fist.P3 = p3;
        calib.RingFullFist = fist;
        shm.Left.Calib.WithoutController = calib;
        shm.Right.CouplingPinkyWeight = 0.25f;
        shm.Right.Reserved.V1 = 0xABCDu;
        acc.Write(0, ref shm);

        // left 16 + calib 64 + [1] 644 + ringFullFist 516 + [3] 96 + quat 16 + [3] 12
        Check(acc.ReadSingle(16 + 64 + 644 + 516 + 96 + 16 + 12) == 42.0f, "nested calib value at its C++ offset");
        Check(acc.ReadUInt32(8) == 7u, "guiHeartbeat at offset 8");
        Check(acc.ReadSingle(1368 + 44) == 0.25f, "right.couplingPinkyWeight at its C++ offset");
        Check(acc.ReadUInt32(1368 + 56 + 4) == 0xABCDu, "right.reserved[1] at its C++ offset");

        acc.Read(0, out PinkyAssistConfigShm back);
        PoseData backPose = back.Left.Calib[1].RingFullFist[3];
        Check(backPose.Quat[3] == 42.0f, "round trip through the accessor");
    }
}
