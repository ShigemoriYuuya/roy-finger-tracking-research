// PINKY_WIP: Windows x64 Phase 0 client. No installation or configuration changes.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <openvr.h>
#include "channel.hpp"
#include <filesystem>
#include <fstream>
#include <iostream>
#include <sstream>
#include <stdexcept>
#include <string>

namespace fs = std::filesystem;
using namespace lab;

namespace {
struct Session {
    HANDLE mutex{}, map{};
    Link* channel{};
    bool running{};
    ~Session() {
        if (channel) {
            InterlockedExchange64(&channel->lease, 0);
            UnmapViewOfFile(channel);
        }
        if (map) CloseHandle(map);
        if (mutex) CloseHandle(mutex);
        if (running) vr::VR_Shutdown();
    }
    void connect(bool required) {
        mutex = CreateMutexW(nullptr, FALSE, owner);
        if (!mutex || GetLastError() == ERROR_ALREADY_EXISTS)
            throw std::runtime_error("Another lab probe is running or the writer name is unavailable.");
        if (!required) return;
        // PINKY_WIP R2: versioned name and header check before the first command is written.
        const char* error = "";
        channel = openClient(mapping, map, error);
        if (!channel) throw std::runtime_error(error);
    }
};
void check(vr::EVRInputError error, const char* name) {
    if (error != vr::VRInputError_None)
        throw std::runtime_error(std::string(name) + " failed, OpenVR input error " + std::to_string(error));
}

struct Input {
    vr::IVRInput* api{};
    vr::VRActiveActionSet_t set{};
    vr::VRActionHandle_t action{};
    bool poll() {
        check(api->UpdateActionState(&set, sizeof set, 1), "UpdateActionState");
        vr::InputSkeletalActionData_t data{};
        check(api->GetSkeletalActionData(action, &data, sizeof data), "GetSkeletalActionData");
        return data.bActive;
    }
    void start(Session& session, const fs::path& dir, const std::string& side) {
        vr::EVRInitError error{};
        if (!vr::VR_Init(&error, vr::VRApplication_Background))
            throw std::runtime_error(vr::VR_GetVRInitErrorAsEnglishDescription(error));
        session.running = true;
        api = vr::VRInput();
        if (!api) throw std::runtime_error("IVRInput unavailable.");
        check(api->SetActionManifestPath((dir / "actions.json").u8string().c_str()), "manifest");
        check(api->GetActionSetHandle("/actions/lab", &set.ulActionSet), "action set");
        check(api->GetActionHandle(("/actions/lab/in/" + side).c_str(), &action), "hand action");
        const auto deadline = GetTickCount64() + 5000;
        while (!poll()) {
            if (GetTickCount64() >= deadline)
                throw std::runtime_error("Inactive skeleton. Check the selected hand and lab skeleton binding.");
            Sleep(25);
        }
        uint32_t count{};
        check(api->GetBoneCount(action, &count), "bone count");
        if (count != 31) throw std::runtime_error("Expected 31 bones.");
    }
};

void bones(std::ostream& out, const Bone* pose) {
    out << '{';
    for (int i : {0,1,16,17,18,19,20,21,22,23,24,25,29,30}) {
        if (i) out << ',';
        out << '"' << i << "\":";
        const auto& b = pose[i];
        if (!valid(b)) { out << "null"; continue; }
        const auto& p = b.position.v;
        const auto& q = b.orientation;
        out << '[' << p[0] << ',' << p[1] << ',' << p[2] << ',' << q.w << ','
            << q.x << ',' << q.y << ',' << q.z << ']';
    }
    out << '}';
}

void summary(std::ostream& out, const Input& in, vr::EVRSummaryType type) {
    vr::VRSkeletalSummaryData_t data{};
    auto err = in.api->GetSkeletalSummaryData(in.action, type, &data);
    out << "{\"error\":" << int(err) << ",\"curl\":";
    bool ok = err == vr::VRInputError_None;
    for (float f : data.flFingerCurl) ok = ok && std::isfinite(f) && f >= 0 && f <= 1;
    if (!ok) out << "null";
    else {
        out << '[';
        for (int i = 0; i < 5; ++i) out << (i ? "," : "") << data.flFingerCurl[i];
        out << ']';
    }
    out << '}';
}

struct Stage {
    Mode mode;
    int index; // replay window 0..19, otherwise negative
    unsigned age;
    const char* instruction;
};

Stage schedule(const std::string& op, unsigned t) {
    if (op == "observe") return {Observe, -1, t, "Observe: 30 s"};
    // PINKY_WIP 02A: pinky, splay and extend are separate no-replay captures with their own file IDs
    // (REVIEW_OPUS_5_5_02, consultations 1 and 4). Same 4 s holds and stage numbers as record.
    static const char* record[] = {"Open", "Close", "Open again", "Close again",
                                   "Splay", "Slight extension", "Slowly open and close"};
    static const char* pinky[] = {"A: index straight, middle+ring gripped, pinky OPEN", "B: keep the hand, close ONLY the pinky",
                                  "A: pinky open", "B: pinky closed", "A: pinky open", "B: pinky closed",
                                  "A: pinky open, hold"};
    static const char* splay[] = {"Open naturally", "Close", "Open naturally", "Spread sideways, do not bend",
                                  "Back to natural open", "Spread sideways, do not bend", "Back to natural open, hold"};
    static const char* extend[] = {"Open naturally", "Close", "Open naturally", "Bend back slightly",
                                   "Back to natural open", "Bend back slightly", "Back to natural open, hold"};
    const char* const* cues = op == "record" ? record : op == "pinky" ? pinky : op == "splay" ? splay :
                              op == "extend" ? extend : nullptr;
    if (cues) {
        unsigned i = t < 24000 ? t / 4000 : 6;
        return {Observe, int(i)-7, t-4000*i, cues[i]};
    }
    // PINKY_WIP 02C: trialr0 is the right-hand Range 0 trial with a pinky-only A/B (REVIEW_OPUS_5_5_02B 2.3).
    // Same timing, modes and windows as trial; only the instructions differ. B is held from 4 s to the end.
    const bool r0 = op == "trialr0";
    if (t < 4000) return {SaveOpen, -4, t, r0 ? "A: index straight, middle+ring pressed to the grip, pinky OPEN. Hold."
                                            : "Open hand now. Hold until the next cue."};
    if (t < 8000) return {SaveClosed, -3, t-4000, r0 ? "B: keep the hand, close ONLY the pinky. Hold."
                                                    : "Make a full fist now. Hold."};
    if (t < 14000) return {Observe, -2, t-8000, r0 ? "Keep B (pinky closed) STILL. No replay yet."
                                                  : "Keep the chosen physical gesture STILL through all 20 windows."};
    // PINKY_WIP 02C: keep the same pose until the end cue at 57 s (REVIEW_OPUS_5_5_02B 5); matches cue_voice.ps1.
    if (t >= 54000) return {Observe, -1, t-54000, "Replay off. Keep the same pose until the end at 57 s."};
    int n = int(t - 14000) / 2000;
    bool open = n % 4 == 0 || n % 4 == 3;
    // PINKY_WIP 02A P3: the console shows only time and window number, never which pose is replayed.
    return {open ? ReplayOpen : ReplayClosed, n, (t - 14000) % 2000, "replay window"};
}

// PINKY_WIP R4: per-range evidence for the end record.
struct RangeLog {
    unsigned frames{}, refused{}, lapses{}, why{}, serial{};
    uint64_t firstRefusedMs{};
    bool released{};
};
std::string whyText(unsigned why) {
    std::string s;
    const std::pair<unsigned, const char*> names[] = {
        {InvalidBone, "invalid-bone"}, {NotSaved, "not-saved"}, {WristMoved, "wrist-moved"}, {Lapsed, "lapsed"}};
    for (const auto& [bit, name] : names)
        if (why & bit) s += (s.empty() ? "" : "|") + std::string(name);
    return s.empty() ? "none" : s;
}
std::string quoted(const std::string& text) {
    std::string s = "\"";
    for (unsigned char c : text) {
        if (c == '"' || c == '\\') s += '\\';
        if (c >= 0x20) s += static_cast<char>(c);
    }
    return s + '"';
}

// PINKY_WIP R4: shared with format_test so the analysis is checked against the real writer.
void writeDriver(std::ostream& row, unsigned r, const Frame& f, uint64_t start) {
    row << ",\"driver" << r << "\":{\"ms\":" << f.tick-start << ",\"serial\":" << f.serial
        << ",\"applied\":" << f.applied << ",\"saved\":" << f.saved
        << ",\"refused\":" << f.refused << ",\"lapses\":" << f.lapses
        << ",\"why\":" << f.why << ",\"refusedMs\":";
    if (f.refusedTick) row << f.refusedTick - start;
    else row << "null";
    row << ",\"raw\":";
    bones(row, f.raw);
    row << ",\"sent\":";
    bones(row, f.sent);
    row << '}';
}
void writeEnd(std::ostream& out, const std::string& failure, uint64_t t, unsigned rows, bool channel,
              unsigned mask, const RangeLog* log) {
    out << "{\"end\":" << (failure.empty() ? "\"complete\"" : "\"aborted\"")
        << ",\"t\":" << t << ",\"rows\":" << rows;
    if (!failure.empty()) out << ",\"reason\":" << quoted(failure);
    if (channel) {
        out << ",\"ranges\":{";
        bool first = true;
        for (unsigned r=0; r<2; ++r) {
            if (!(mask & (1u << r))) continue;
            const auto& g = log[r];
            out << (first ? "" : ",") << "\"" << r << "\":{\"frames\":" << g.frames
                << ",\"released\":" << (g.released ? "true" : "false") << ",\"refused\":" << g.refused
                << ",\"lapses\":" << g.lapses << ",\"why\":" << g.why << ",\"serial\":" << g.serial
                << ",\"firstRefusedMs\":";
            if (g.firstRefusedMs) out << g.firstRefusedMs;
            else out << "null";
            out << '}';
            first = false;
        }
        out << '}';
    }
    out << "}\n";
}

int run(const std::string& op, const std::string& side, unsigned mask) {
    wchar_t path[32768]{};
    auto length = GetModuleFileNameW(nullptr, path, 32768);
    if (!length || length == 32768) throw std::runtime_error("Cannot locate the probe.");
    const auto dir = fs::path(path).parent_path();
    const auto runs = dir / "../../../runs";
    fs::create_directories(runs);
    const bool trial = op == "trial" || op == "trialr0";
    const unsigned hand = side == "right" ? 1 : 0;
    // PINKY_WIP 02C: trialr0 replays the right hand's Range 0 only; refuse anything else before connecting.
    if (op == "trialr0" && (hand != 1 || mask != 1))
        throw std::runtime_error("trialr0 accepts only the right hand and Range 0.");
    Session session;
    session.connect(op != "observe");
    Input input;
    input.start(session, dir, side);
    const auto start = GetTickCount64();
    const unsigned id = ((GetCurrentProcessId() ^ static_cast<unsigned>(start)) & 0xffffffu) | 1u;
    const auto file = runs / (op + "_" + side + "_" + std::to_string(mask) + "_" +
                               std::to_string(start) + ".jsonl");
    if (fs::exists(file)) throw std::runtime_error("Run file exists.");
    std::ofstream out;
    out.exceptions(std::ios::badbit | std::ios::failbit);
    out.open(file);
    vr::BoneIndex_t parent[31]{};
    check(input.api->GetBoneHierarchy(input.action, parent, 31), "hierarchy");
    out << "{\"op\":\"" << op << "\",\"hand\":\"" << side << "\",\"mask\":" << mask << ",\"parent\":[";
    for (int i=0; i<31; ++i) out << (i ? "," : "") << parent[i];
    out << "]}\n";
    if (op == "trialr0")
        std::cout << "Right hand, Range 0 only. Grip: index straight, middle and ring pressed to the grip.\n"
                     "0-4 s pinky open (A), 4-8 s close only the pinky (B), then keep B until the end at 57 s."
                  << std::endl;
    std::cout << "Saving " << file.filename().string() << ". Ctrl+C to stop." << std::endl;
    int previous = -100;
    unsigned seen = 0, rows = 0;
    uint64_t handle = 0, stampedAt = 0;
    uint64_t last[2]{start,start};
    RangeLog log[2]{};
    std::string failure;
    const unsigned duration = trial ? 57000u : 30000u;
    try {
        for (;;) {
            auto now = GetTickCount64();
            auto t = static_cast<unsigned>(now - start);
            if (t >= duration) break;
            auto step = schedule(op, t);
            if (step.index != previous) {
                std::cout << t << " ms  " << step.index << "  " << step.instruction << std::endl;
                previous = step.index;
            }
            if (!input.poll()) {
                failure = "Action inactive.";
                break;
            }
            const unsigned req = request(id, hand, mask, step.mode);
            if (session.channel) {
                // PINKY_WIP R1: never renew a lease the driver may already have dropped.
                const auto writeNow = GetTickCount64();
                if (stampedAt && writeNow - stampedAt >= static_cast<uint64_t>(clientStallMs)) {
                    failure = "Probe stalled for " + std::to_string(writeNow - stampedAt) +
                              " ms; the lease may have lapsed.";
                    break;
                }
                InterlockedExchange64(&session.channel->lease, stamp(req, writeNow));
                stampedAt = writeNow;
            }
            // PINKY_WIP R4: build the whole row first so an abort never leaves a partial line.
            std::ostringstream row;
            row.precision(9);
            row << "{\"t\":" << t << ",\"stage\":" << step.index << ",\"age\":" << step.age
                << ",\"mode\":" << step.mode << ",\"animation\":";
            summary(row, input, vr::VRSummaryType_FromAnimation);
            row << ",\"device\":";
            summary(row, input, vr::VRSummaryType_FromDevice);
            for (unsigned r=0; r<2; ++r) {
                Pose p{};
                auto err = input.api->GetSkeletalBoneData(input.action, vr::VRSkeletalTransformSpace_Parent,
                                                           static_cast<vr::EVRSkeletalMotionRange>(r), p, 31);
                row << ",\"app" << r << "\":";
                if (err == vr::VRInputError_None) bones(row, p);
                else row << "null";
                if (!session.channel || !(mask & (1u << r))) continue;
                auto& box = session.channel->box[hand*2+r];
                if (InterlockedCompareExchange(&box.ready, 1, 1) == 1) {
                    Frame f = box.frame;
                    InterlockedExchange(&box.ready, 0);
                    const auto readNow = GetTickCount64();
                    if (f.request == req && f.tick <= readNow && readNow-f.tick < 150) {
                        if (handle && handle != f.handle && failure.empty()) failure = "Component changed.";
                        handle = f.handle;
                        seen |= 1u << r;
                        last[r] = now;
                        auto& g = log[r];
                        ++g.frames;
                        g.refused = f.refused;
                        g.lapses = f.lapses;
                        g.why = f.why;
                        g.serial = f.serial;
                        if (f.refusedTick && !g.firstRefusedMs) g.firstRefusedMs = f.refusedTick - start;
                        // Release confirmed by a fresh unmodified frame after the last replay window.
                        if (trial && step.index == -1 && t >= 54000 && f.tick - start >= 54000 && !f.applied)
                            g.released = true;
                        writeDriver(row, r, f, start);
                        // PINKY_WIP R1/R4: keep the evidence in this row, then stop.
                        const std::string range = std::to_string(r);
                        if (!failure.empty()) {
                            // Keep the first reason.
                        } else if (f.lapses) {
                            failure = "Lease lapsed or stream stalled on range " + range + " (lapses=" +
                                      std::to_string(f.lapses) + ").";
                        } else if (trial && f.refused) {
                            failure = "Replay refused on range " + range + ": " + std::to_string(f.refused) +
                                      " frame(s), " + whyText(f.why) + ", first at " +
                                      std::to_string(f.refusedTick - start) + " ms.";
                        } else if (trial && step.index >= 0 && f.applied != step.mode) {
                            failure = "Replay not applied on range " + range + ".";
                        }
                    }
                }
                if (trial && now-last[r] > 750 && failure.empty())
                    failure = "No recent frame in range " + std::to_string(r) + ".";
            }
            row << "}\n";
            out << row.str();
            ++rows;
            if (!failure.empty()) break;
            Sleep(10);
        }
    } catch (const std::exception& ex) {
        if (failure.empty()) failure = ex.what();
    }
    if (session.channel) InterlockedExchange64(&session.channel->lease, 0);
    if (failure.empty() && session.channel && !seen) failure = "No raw frames. Check master switch and hand path.";
    for (unsigned r=0; r<2 && failure.empty(); ++r)
        if (trial && (mask & (1u << r)) && !log[r].released)
            failure = "No release confirmation on range " + std::to_string(r) + ".";
    // PINKY_WIP R4: the end record is the only proof of a complete take.
    try {
        writeEnd(out, failure, GetTickCount64() - start, rows, session.channel != nullptr, mask, log);
        out.close();
    } catch (const std::exception&) {
        std::cerr << "Could not write the end record; the take is not usable.\n";
        return 1;
    }
    if (!failure.empty()) {
        std::cerr << "ABORTED: " << failure << " The take is kept for diagnosis only.\n";
        return 1;
    }
    std::cout << "Finished. Observed driver mask " << seen << " (1=With, 2=Without)." << std::endl;
    return 0;
}
} // namespace

// PINKY_WIP 02C: argument check shared with format_test. Returns the range mask, or 0 if refused.
unsigned accepted(int argc, const std::string& op, const std::string& side, const std::string& ranges) {
    const bool capture = op=="observe" || op=="record" || op=="pinky" || op=="splay" || op=="extend";
    if (op == "trialr0") return argc == 3 && side == "right" ? 1u : 0u;
    if (side != "left" && side != "right") return 0;
    if (capture) return argc == 3 ? 3u : 0u;
    if (op == "trial" && argc == 4)
        return ranges=="both" ? 3u : ranges=="with" ? 1u : ranges=="without" ? 2u : 0u;
    return 0;
}

int main(int argc, char** argv) try {
    std::string op = argc>1 ? argv[1] : "", side = argc>2 ? argv[2] : "";
    std::string ranges = argc>3 ? argv[3] : "both";
    if (const unsigned mask = accepted(argc, op, side, ranges))
        return run(op, side, mask);
    std::cerr << "pinky_probe observe|record|pinky|splay|extend left|right\n"
              << "pinky_probe trial left|right with|without|both\n"
              << "pinky_probe trialr0 right\n";
    return 2;
} catch (const std::exception& ex) {
    std::cerr << ex.what() << '\n';
    return 1;
}
