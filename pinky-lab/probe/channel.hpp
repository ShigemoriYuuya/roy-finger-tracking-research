// PINKY_WIP: local x64 diagnostic transport. Include Windows and the relevant OpenVR header first.
#pragma once
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <cmath>

namespace lab {
using Bone = vr::VRBoneTransform_t;
using Pose = Bone[31];
static_assert(sizeof(Bone) == 32);
// PINKY_WIP: the layout differs from V1, so the names differ too. A V1 probe or driver cannot open
// this channel, and a V2 probe checks the header before writing any command.
inline constexpr wchar_t mapping[] = L"Local\\RoyPinkyLabProbeV2";
inline constexpr wchar_t owner[] = L"Local\\RoyPinkyLabProbeWriterV2";
inline constexpr uint32_t magic = 0x3250424cu; // "LBP2"
inline constexpr uint32_t version = 2;
enum Mode : unsigned { Observe = 1, SaveOpen, SaveClosed, ReplayOpen, ReplayClosed };
// Why a replay frame was refused. Accumulated per session in Frame::why.
enum Why : unsigned { InvalidBone = 1, NotSaved = 2, WristMoved = 4, Lapsed = 8 };

struct Frame {
    uint64_t tick, handle;
    uint64_t refusedTick; // tick of the first refused replay frame in this session, 0 if none
    unsigned serial, request, applied, saved;
    unsigned refused;     // replay frames refused in this session, including unreported ones
    unsigned lapses;      // times this session resumed after its lease expired or its stream stalled
    unsigned why;         // OR of Why for every refused frame
    unsigned reserved;
    Pose raw, sent;
};
struct Mailbox {
    volatile LONG ready; // 0 producer owns data, 1 consumer owns data
    Frame frame;
};
struct Link {
    volatile LONG magic;  // published last by the driver
    uint32_t version, bytes, reserved;
    volatile LONG64 lease;
    Mailbox box[4]; // left with, left without, right with, right without
};
static_assert(sizeof(Frame) == 2040 && sizeof(Mailbox) == 2048 && sizeof(Link) == 8216);
static_assert(offsetof(Link, lease) == 16 && offsetof(Link, box) == 24);

inline unsigned request(unsigned session, unsigned hand, unsigned mask, Mode mode) noexcept {
    return (session << 8) | (hand << 6) | (mask << 4) | mode;
}
inline LONG64 stamp(unsigned req, uint64_t now) noexcept {
    return static_cast<LONG64>((now << 32) | req);
}
// PINKY_WIP: the probe may stamp a tick read after the driver's own clock read, so accept a
// slightly future stamp instead of silently skipping (and not reporting) that frame.
// The probe aborts instead of renewing a lease older than clientStallMs, and the driver voids a
// session that resumes after a lapse, so a stalled client never resumes a trial silently.
inline constexpr int leaseMs = 250, futureMs = 64, clientStallMs = 200;
inline unsigned active(LONG64 word, uint64_t now) noexcept {
    const auto age = static_cast<int32_t>(static_cast<uint32_t>(now) -
                                          static_cast<uint32_t>(uint64_t(word) >> 32));
    return age > -futureMs && age < leaseMs ? static_cast<unsigned>(word) : 0;
}
inline bool valid(const Bone& b) noexcept {
    for (float v : b.position.v)
        if (!std::isfinite(v) || std::abs(v) > 2.f) return false;
    const auto& q = b.orientation;
    float n = q.w*q.w + q.x*q.x + q.y*q.y + q.z*q.z;
    return std::isfinite(n) && n > 0.98f && n < 1.02f;
}

// PINKY_WIP: driver side. Returns null if the name is taken (for example a second lab driver).
inline Link* createServer(const wchar_t* name, HANDLE& map) noexcept {
    map = CreateFileMappingW(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE, 0, sizeof(Link), name);
    if (!map) return nullptr;
    Link* link = nullptr;
    if (GetLastError() != ERROR_ALREADY_EXISTS)
        link = static_cast<Link*>(MapViewOfFile(map, FILE_MAP_ALL_ACCESS, 0, 0, sizeof(Link)));
    if (!link) {
        CloseHandle(map);
        map = nullptr;
        return nullptr;
    }
    link->version = version;
    link->bytes = sizeof(Link);
    InterlockedExchange(&link->magic, static_cast<LONG>(magic));
    return link;
}

// PINKY_WIP: probe side. Rejects a missing, smaller or differently versioned channel before any write.
inline Link* openClient(const wchar_t* name, HANDLE& map, const char*& error) noexcept {
    map = OpenFileMappingW(FILE_MAP_ALL_ACCESS, FALSE, name);
    if (!map) {
        error = "Lab driver unavailable. No trial started.";
        return nullptr;
    }
    auto* link = static_cast<Link*>(MapViewOfFile(map, FILE_MAP_ALL_ACCESS, 0, 0, sizeof(Link)));
    if (link && (static_cast<uint32_t>(InterlockedCompareExchange(&link->magic, 0, 0)) != magic ||
                 link->version != version || link->bytes != sizeof(Link))) {
        UnmapViewOfFile(link);
        link = nullptr;
    }
    if (!link) {
        error = "Incompatible lab driver channel. Rebuild and register the matching lab driver.";
        CloseHandle(map);
        map = nullptr;
    }
    return link;
}

// PINKY_WIP: replay an Aux transform only if its wrist frame is still compatible.
inline bool sameWrist(const Bone& a, const Bone& b) noexcept {
    float d2 = 0.f;
    for (int i=0; i<3; ++i) {
        const float d = a.position.v[i] - b.position.v[i];
        d2 += d*d;
    }
    const auto& p = a.orientation;
    const auto& q = b.orientation;
    const auto dot = [](const auto& l, const auto& r) {
        return l.w*r.w + l.x*r.x + l.y*r.y + l.z*r.z;
    };
    return d2 <= 1.e-6f && std::abs(dot(p,q)) >= .9998477f * std::sqrt(dot(p,p)*dot(q,q));
}

// PINKY_WIP: state lives in the driver, never accept bone values from IPC.
// Called under the existing stream lock, after smoothing and before the original callback.
inline constexpr int indices[] = {21, 22, 23, 24, 25, 30};
struct Trial {
    unsigned session{}, saved{}, serial{}, refused{}, lapses{}, why{};
    uint64_t last{}, refusedTick{};
    bool lapsed{}; // a frame of this stream arrived without a valid lease after the session began
    Bone pose[2][6]{};
    Bone wrist[2]{};
    void sample(Link* link, uint64_t now, uint64_t handle, unsigned hand, unsigned range,
                const Bone* raw, Bone* sent) noexcept {
        if (!link || hand > 1 || range > 1) return;
        const auto req = active(InterlockedCompareExchange64(&link->lease, 0, 0), now);
        const unsigned mode = req & 15u;
        if (!(req >> 8) || mode < Observe || mode > ReplayClosed ||
            (req & 0xc0u) != (hand << 6) || !(req & (16u << range))) {
            // Expired, cleared or retargeted: pass through without telemetry, remember the gap.
            if (session) lapsed = true;
            return;
        }
        if ((req >> 8) != session) {
            session = req >> 8;
            saved = serial = refused = lapses = why = 0;
            refusedTick = 0;
            lapsed = false;
        } else if (lapsed || now - last >= static_cast<uint64_t>(leaseMs)) {
            // The same session after a lapse is void: no save and no replay until a new session.
            ++lapses;
            lapsed = false;
            saved = 0;
        }
        last = now;
        ++serial;
        bool ok = valid(raw[1]) && valid(sent[1]);
        for (int i : indices) ok = ok && valid(raw[i]) && valid(sent[i]);
        unsigned applied = 0;
        if (mode == SaveOpen || mode == SaveClosed) {
            if (ok && !lapses) {
                const unsigned slot = mode - SaveOpen;
                wrist[slot] = raw[1];
                for (int i=0; i<6; ++i) pose[slot][i] = raw[indices[i]];
                saved |= 1u << slot;
            }
        } else if (mode == ReplayOpen || mode == ReplayClosed) {
            unsigned reason = 0;
            if (lapses) reason = Lapsed;
            else if (!ok) reason = InvalidBone;
            else if (saved != 3) reason = NotSaved;
            else if (!sameWrist(wrist[0], sent[1]) || !sameWrist(wrist[1], sent[1])) reason = WristMoved;
            if (!reason) {
                for (int i=0; i<6; ++i) sent[indices[i]] = pose[mode - ReplayOpen][i];
                applied = mode;
            } else {
                ++refused;
                why |= reason;
                if (!refusedTick) refusedTick = now;
            }
        }
        auto& box = link->box[hand*2 + range];
        if (InterlockedCompareExchange(&box.ready, 0, 0) != 0) return;
        auto& f = box.frame;
        f.tick = now;
        f.handle = handle;
        f.refusedTick = refusedTick;
        f.serial = serial;
        f.request = req;
        f.applied = applied;
        f.saved = saved;
        f.refused = refused;
        f.lapses = lapses;
        f.why = why;
        f.reserved = 0;
        std::memcpy(f.raw, raw, sizeof(Pose));
        std::memcpy(f.sent, sent, sizeof(Pose));
        InterlockedExchange(&box.ready, 1);
    }
};
} // namespace lab
