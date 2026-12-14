// PINKY_WIP: compare CLR offsets with the compiled C++ layout. No MMF access.
using System;
using System.Collections.Generic;
using System.IO;
using System.Reflection;
using System.Runtime.InteropServices;

[StructLayout(LayoutKind.Sequential, Pack = 4)]
struct Request {
    public uint magic, version, bytes, seq, session, requestedRevision, watchMask, heartbeatMs;
}

[StructLayout(LayoutKind.Sequential, Pack = 4)]
unsafe struct Slot {
    public uint flags, sampleId, tickMs, generation;
    public float input, remapped, target, actual, ring, delayed, snr, residualDeg;
    public fixed float raw[24];
}

[StructLayout(LayoutKind.Sequential, Pack = 4)]
struct Feedback {
    public uint magic, version, bytes, seq, session, appliedRevision, status, availableMask;
    public Slot leftWith, leftWithout, rightWith, rightWithout;
}

class CompareLayout {
    static void Main(string[] args) {
        var fields = new Dictionary<string, int>();
        foreach (var t in new[] {typeof(Request), typeof(Slot), typeof(Feedback)}) {
            fields.Add(t.Name, Marshal.SizeOf(t));
            foreach (var f in t.GetFields(BindingFlags.Public | BindingFlags.Instance))
                fields.Add(t.Name + "." + f.Name, Marshal.OffsetOf(t, f.Name).ToInt32());
        }
        fields.Add("Slot.raw[23]", fields["Slot.raw"] + 23*sizeof(float));
        int total = fields.Count;
        foreach (string line in File.ReadLines(args[0])) {
            var tokens = line.Split(' ');
            if (!fields.Remove(tokens[0], out int value) || value != int.Parse(tokens[1]))
                throw new Exception("Mismatch: " + line);
        }
        if (fields.Count > 0) throw new Exception("Missing C++ entries.");
        Console.WriteLine($"PASS: C++ and C# agree on all {total} sizes and offsets (32/144/608 bytes)");
    }
}
