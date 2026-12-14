// PINKY_WIP R4: writes sample takes with the probe's own JSON writers, without OpenVR at runtime.
// test_analysis.py reads the files to prove that the writer and the analysis agree.
#include <limits>
#define main probe_main
#include "probe.cpp"
#undef main

namespace {
void row(std::ostream& out, unsigned t, int stage, unsigned mode, const Frame* f, uint64_t start) {
    out << "{\"t\":" << t << ",\"stage\":" << stage << ",\"age\":0,\"mode\":" << mode
        << ",\"animation\":{\"error\":0,\"curl\":[0,0,0,0,0.5]},\"device\":{\"error\":0,\"curl\":null}"
        << ",\"app0\":";
    bones(out, f->sent);
    out << ",\"app1\":null";
    writeDriver(out, 0, *f, start);
    out << "}\n";
}
} // namespace

// PINKY_WIP 02A: the schedule keeps its timing; the trial console no longer names the replayed pose.
int checkSchedule() {
    int bad = 0;
    auto expect = [&](bool ok, const char* what, unsigned t) {
        if (!ok) { std::cerr << "schedule: " << what << " at " << t << " ms\n"; ++bad; }
    };
    for (unsigned t = 0; t < 57000; t += 50) {
        const auto s = schedule("trial", t);
        if (t < 4000) expect(s.mode == SaveOpen && s.index == -4, "save open", t);
        else if (t < 8000) expect(s.mode == SaveClosed && s.index == -3, "save closed", t);
        else if (t < 14000) expect(s.mode == Observe && s.index == -2, "hold", t);
        else if (t >= 54000) expect(s.mode == Observe && s.index == -1, "release", t);
        else {
            const int n = int(t - 14000) / 2000;
            const bool open = n % 4 == 0 || n % 4 == 3;
            expect(s.index == n && s.age == (t - 14000) % 2000, "window timing", t);
            expect(s.mode == (open ? ReplayOpen : ReplayClosed), "ABBA order", t);
            expect(std::string(s.instruction) == "replay window", "window label hides A/B", t);
        }
    }
    for (const char* op : {"record", "pinky", "splay", "extend"})
        for (unsigned t = 0; t < 30000; t += 50) {
            const auto s = schedule(op, t);
            const unsigned i = t < 24000 ? t / 4000 : 6;
            expect(s.mode == Observe && s.index == int(i) - 7 && s.age == t - 4000 * i, op, t);
        }
    // PINKY_WIP 02C: trialr0 keeps trial's timing, modes and hidden window labels; only the cues differ.
    for (unsigned t = 0; t < 57000; t += 10) {
        const auto a = schedule("trial", t), b = schedule("trialr0", t);
        expect(a.mode == b.mode && a.index == b.index && a.age == b.age, "trialr0 timing equals trial", t);
        if (b.index >= 0) expect(std::string(b.instruction) == "replay window", "trialr0 hides A/B", t);
    }
    for (unsigned t : {3999u, 4000u, 7999u, 8000u, 13999u, 14000u, 53999u, 54000u, 56999u}) {
        const auto a = schedule("trial", t), b = schedule("trialr0", t);
        expect(a.mode == b.mode && a.index == b.index, "trialr0 boundary", t);
    }
    expect(std::string(schedule("trialr0", 0).instruction).find("pinky OPEN") != std::string::npos, "r0 A cue", 0);
    expect(std::string(schedule("trialr0", 4000).instruction).find("close ONLY the pinky") != std::string::npos,
           "r0 B cue", 4000);
    expect(std::string(schedule("trialr0", 8000).instruction).find("Keep B") != std::string::npos, "r0 hold", 8000);
    expect(std::string(schedule("trial", 4000).instruction) == "Make a full fist now. Hold.", "trial cue kept", 4000);
    for (const char* op : {"trial", "trialr0"})
        expect(std::string(schedule(op, 54000).instruction).find("until the end at 57 s") != std::string::npos,
               "release cue holds to 57 s", 54000);
    expect(std::string(schedule("record", 16000).instruction) == "Splay", "record cue unchanged", 16000);
    expect(std::string(schedule("observe", 100).instruction) == "Observe: 30 s", "observe cue", 100);
    return bad;
}

// PINKY_WIP 02C: trialr0 accepts only "trialr0 right"; every other hand or range is refused.
int checkArguments() {
    int bad = 0;
    struct Case { int argc; const char *op, *side, *ranges; unsigned mask; };
    const Case cases[] = {
        {3, "trialr0", "right", "both", 1}, {3, "trialr0", "left", "both", 0}, {4, "trialr0", "right", "with", 0},
        {4, "trialr0", "right", "without", 0}, {4, "trialr0", "right", "both", 0}, {3, "trialr0", "", "both", 0},
        {4, "trial", "left", "without", 2}, {4, "trial", "right", "with", 1}, {4, "trial", "right", "both", 3},
        {3, "trial", "right", "both", 0}, {4, "trial", "up", "with", 0}, {3, "pinky", "right", "both", 3},
        {4, "pinky", "right", "with", 0}, {3, "observe", "left", "both", 3}, {3, "nothing", "left", "both", 0}};
    for (const auto& c : cases)
        if (accepted(c.argc, c.op, c.side, c.ranges) != c.mask) {
            std::cerr << "arguments: " << c.op << ' ' << c.side << ' ' << c.ranges << " (argc " << c.argc << ")\n";
            ++bad;
        }
    return bad;
}

int main(int argc, char** argv) {
    if (argc != 2) return 2;
    if (checkSchedule()) return 3;
    if (checkArguments()) return 4;
    std::ofstream out(argv[1]);
    out.precision(9);
    const uint64_t start = 0x1000000000ULL;
    Frame f{};
    for (auto& b : f.raw) b = {{0.01f, -0.002f, 1e-7f, 1}, {0.70710677f, 0, 0, 0.70710677f}};
    std::memcpy(f.sent, f.raw, sizeof(Pose));
    f.sent[22].orientation.w = std::numeric_limits<float>::quiet_NaN(); // invalid bones become null
    f.tick = start + 53900;
    f.handle = 45;
    f.serial = 900;
    f.request = request(5, 0, 1, ReplayClosed);
    f.saved = 3;
    f.refused = 3;
    f.lapses = 0;
    f.why = WristMoved | InvalidBone;
    f.refusedTick = start + 53800;
    out << "{\"op\":\"trial\",\"hand\":\"left\",\"mask\":1,\"parent\":[0]}\n";
    row(out, 53900, 19, ReplayClosed, &f, start);
    RangeLog log[2]{};
    log[0] = RangeLog{1, f.refused, f.lapses, f.why, f.serial, 53800, false};
    writeEnd(out, whyText(f.why) == "invalid-bone|wrist-moved"
                      ? "Replay refused on range 0: 3 frame(s), invalid-bone|wrist-moved, first at 53800 ms."
                      : "unexpected why text \"bad\"",
             53901, 1, true, 1, log);
    return out.good() ? 0 : 1;
}
