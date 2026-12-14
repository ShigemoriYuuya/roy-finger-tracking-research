// PINKY_WIP: independent of vrserver. Checks are active in Release builds.
#define WIN32_LEAN_AND_MEAN
#define NOMINMAX
#include <windows.h>
#include <openvr.h>
#include "channel.hpp"
#include <atomic>
#include <cstdio>
#include <cstdlib>
#include <cwchar>
#include <limits>
#include <thread>

using namespace lab;
#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "FAIL line %d: %s\n", __LINE__, #x); std::exit(1); } } while (0)

namespace {
void fill(Pose& p, float x) {
    for (auto& b : p) b = {{x,0,0,1}, {1,0,0,0}};
}
void example() {
    Link link{};
    Pose raw{}, sent{};
    Trial a{}, other{};
    fill(raw, 0.01f);
    fill(sent, 0.03f);
    auto lease = [&](Mode m, unsigned id=1, unsigned now=1000) {
        link.lease = stamp(request(id, 0, 1, m), now);
    };
    auto sample = [&](unsigned now=1000) {
        link.box[0].ready = 0;
        raw[1].position.v[0] = sent[1].position.v[0] = 0.f;
        a.sample(&link, now, 45, 0, 0, raw, sent);
    };
    sample();
    CHECK(!link.box[0].ready);
    lease(ReplayClosed);
    sample();
    CHECK(link.box[0].frame.applied == 0);
    lease(SaveOpen);
    other.sample(&link,1000,46,1,0,raw,sent);
    other.sample(&link,1000,45,0,1,raw,sent);
    other.sample(&link,1000,45,0,2,raw,sent);
    CHECK(other.saved == 0);
    sample();
    CHECK(a.saved == 1);
    fill(raw, 0.02f);
    lease(SaveClosed);
    sample();
    CHECK(a.saved == 3);
    lease(ReplayOpen);
    sample(1249);
    CHECK(link.box[0].frame.applied == ReplayOpen);
    for (int i=0; i<31; ++i) {
        if (i==1) { CHECK(sent[i].position.v[0]==0); continue; }
        bool target = (i >= 21 && i <= 25) || i==30;
        CHECK(sent[i].position.v[0] == (target ? 0.01f : 0.03f));
        CHECK(raw[i].position.v[0] == 0.02f);
    }
    fill(sent, 0.03f);
    sent[1].position.v[1] = .002f;
    sample(1249);
    CHECK(!link.box[0].frame.applied && sent[30].position.v[0] == 0.03f);
    sent[1].position.v[1] = 0;
    sample(1250);
    CHECK(!link.box[0].ready && sent[22].position.v[0] == 0.03f);
    // PINKY_WIP R1: the same session may not resume after a frame was processed without a lease.
    lease(ReplayClosed,1,1250);
    sample(1250);
    CHECK(sent[30].position.v[0] == 0.03f && !link.box[0].frame.applied);
    CHECK(link.box[0].frame.lapses == 1 && (link.box[0].frame.why & Lapsed));
    fill(sent, 0.03f);
    for (float x : {0.f, std::numeric_limits<float>::infinity(), std::numeric_limits<float>::quiet_NaN()}) {
        raw[22].orientation.w = x;
        sample(1251);
        CHECK(link.box[0].frame.applied == 0 && sent[30].position.v[0] == 0.03f);
    }
    fill(raw, 0.02f);
    lease(ReplayClosed,2,1300);
    sample(1300);
    CHECK(!a.saved && !link.box[0].frame.applied);
    lease(SaveOpen,2,1301);
    sample(1301);
    lease(SaveClosed,2,1801);
    sample(1801);
    // PINKY_WIP R1: a 500 ms stall inside one session voids it instead of keeping half a capture.
    CHECK(a.saved == 0 && a.lapses == 1 && link.box[0].frame.lapses == 1);
    CHECK(active(stamp(42,0xfffffff0), 0x100000002ULL)==42);
    CHECK(!active(stamp(42,0xfffffff0), 0x1000000eaULL));
    // PINKY_WIP: a stamp up to one scheduler tick ahead stays active; far future or stale does not.
    CHECK(active(stamp(42,1001), 1000)==42 && active(stamp(42,1063), 1000)==42);
    CHECK(!active(stamp(42,1064), 1000) && !active(stamp(42,0x100000010ULL), 0xfffffff0ULL+0x80000000ULL));
    CHECK(active(stamp(42,0x100000005ULL), 0xffffffffULL)==42);
}

// PINKY_WIP: a refused replay must stay visible while the mailbox is still full.
void refusal() {
    Link link{};
    Pose raw{}, sent{};
    Trial t{};
    fill(raw, 0.01f);
    fill(sent, 0.03f);
    raw[1].position.v[0] = sent[1].position.v[0] = 0.f;
    auto step = [&](Mode m, unsigned id, uint64_t now) {
        link.lease = stamp(request(id, 0, 1, m), now);
        t.sample(&link, now, 45, 0, 0, raw, sent);
    };
    step(SaveOpen, 1, 1000);
    link.box[0].ready = 0;
    step(SaveClosed, 1, 1010);
    link.box[0].ready = 0;
    step(ReplayOpen, 1, 1020);
    CHECK(link.box[0].frame.applied == ReplayOpen && !link.box[0].frame.refused);
    sent[1].position.v[1] = .002f;
    step(ReplayOpen, 1, 1030); // mailbox still full: this frame is not delivered
    CHECK(link.box[0].frame.refused == 0 && t.refused == 1 && t.why == WristMoved && t.refusedTick == 1030);
    sent[1].position.v[1] = 0;
    link.box[0].ready = 0;
    step(ReplayOpen, 1, 1040);
    CHECK(link.box[0].frame.applied == ReplayOpen && link.box[0].frame.refused == 1);
    CHECK(link.box[0].frame.why == WristMoved && link.box[0].frame.refusedTick == 1030);
    link.box[0].ready = 0;
    step(Observe, 1, 1050);
    CHECK(link.box[0].frame.refused == 1);
    link.box[0].ready = 0;
    step(ReplayClosed, 2, 1060); // new session: nothing saved, refused restarts at 1
    CHECK(!link.box[0].frame.applied && link.box[0].frame.refused == 1 && t.saved == 0);
    CHECK(link.box[0].frame.why == NotSaved && link.box[0].frame.refusedTick == 1060);
}

// PINKY_WIP R1: a lease gap of 250 ms or more voids the session. Driver calls every 1 ms, the probe
// stops renewing after the replay command and then renews with the same or a new session id.
void lapseCase(uint64_t base, unsigned gap, bool sameId) {
    Link link{};
    Pose raw{}, sent{};
    Trial t{};
    auto call = [&](uint64_t now) {
        fill(sent, .03f);
        raw[1].position.v[0] = sent[1].position.v[0] = 0.f;
        link.box[0].ready = 0;
        t.sample(&link, now, 45, 0, 0, raw, sent);
    };
    auto lease = [&](Mode m, unsigned id, uint64_t now) { link.lease = stamp(request(id, 0, 1, m), now); };
    fill(raw, .010f);
    lease(SaveOpen, 7, base);
    call(base);
    fill(raw, .020f);
    lease(SaveClosed, 7, base+10);
    call(base+10);
    lease(ReplayOpen, 7, base+20);
    call(base+20);
    CHECK(link.box[0].frame.applied == ReplayOpen && sent[22].position.v[0] == .010f);
    unsigned passthrough = 0;
    for (uint64_t now = base+21; now <= base+20+gap; ++now) {
        call(now);
        if (sent[22].position.v[0] == .030f) {
            ++passthrough;
            CHECK(!link.box[0].ready); // no telemetry while the lease is invalid
        }
    }
    CHECK(passthrough == (gap >= 250 ? gap - 249 : 0));
    lease(ReplayOpen, sameId ? 7 : 8, base+20+gap);
    call(base+21+gap);
    const auto& f = link.box[0].frame;
    CHECK(link.box[0].ready == 1);
    if (gap < 250 && sameId) {
        CHECK(f.applied == ReplayOpen && !f.lapses && !f.refused);
    } else if (sameId) {
        CHECK(!f.applied && f.lapses == 1 && f.refused == 1 && f.why == Lapsed && !f.saved);
        CHECK(sent[22].position.v[0] == .030f);
        // Re-saving inside the void session is ignored. A new trial must start a new session.
        lease(SaveOpen, 7, base+30+gap);
        call(base+30+gap);
        lease(ReplayOpen, 7, base+40+gap);
        call(base+40+gap);
        CHECK(!f.applied && !f.saved && f.lapses == 1 && f.refused == 2);
    } else { // a new id never inherits the old capture, whatever the gap
        CHECK(!f.applied && !f.lapses && f.refused == 1 && f.why == NotSaved);
        lease(SaveOpen, 8, base+30+gap);
        call(base+30+gap);
        lease(SaveClosed, 8, base+40+gap);
        call(base+40+gap);
        lease(ReplayClosed, 8, base+50+gap);
        call(base+50+gap);
        CHECK(f.applied == ReplayClosed && f.saved == 3 && !f.lapses && sent[22].position.v[0] == .020f);
    }
}

// PINKY_WIP R1: one range stalls while the other keeps updating under a fresh lease.
void rangeStall(unsigned gap) {
    Link link{};
    Pose raw{}, sent{};
    Trial t[2]{};
    auto call = [&](unsigned r, uint64_t now) {
        fill(sent, .03f);
        raw[1].position.v[0] = sent[1].position.v[0] = 0.f;
        link.box[r].ready = 0;
        t[r].sample(&link, now, 45, 0, r, raw, sent);
    };
    fill(raw, .010f);
    link.lease = stamp(request(3, 0, 3, SaveOpen), 1000);
    call(0, 1000), call(1, 1000);
    fill(raw, .020f);
    link.lease = stamp(request(3, 0, 3, SaveClosed), 1010);
    call(0, 1010), call(1, 1010);
    uint64_t now = 1020;
    for (; now <= 1020 + gap; now += 10) {
        link.lease = stamp(request(3, 0, 3, ReplayClosed), now);
        call(0, now);
        if (now == 1020) call(1, now);
        CHECK(link.box[0].frame.applied == ReplayClosed && !link.box[0].frame.lapses);
    }
    now = 1020 + gap;
    link.lease = stamp(request(3, 0, 3, ReplayClosed), now);
    call(1, now);
    const auto& f = link.box[1].frame;
    if (gap < 250) CHECK(f.applied == ReplayClosed && !f.lapses);
    else CHECK(!f.applied && f.lapses == 1 && f.why == Lapsed);
    call(0, now);
    CHECK(link.box[0].frame.applied == ReplayClosed && !link.box[0].frame.lapses);
}

void lapse() {
    for (uint64_t base : {1000ULL, 0xffffff80ULL}) // the second crosses the 32-bit tick wrap
        for (unsigned gap : {249u, 250u, 300u, 500u, 750u})
            for (bool same : {true, false}) lapseCase(base, gap, same);
    for (unsigned gap : {240u, 250u, 300u}) rangeStall(gap);
}

// PINKY_WIP R2: V1 and V2 cannot connect in either direction; V2 with V2 carries all four streams.
void compat() {
    CHECK(std::wcscmp(mapping, L"Local\\RoyPinkyLabProbeV1") != 0);
    CHECK(std::wcscmp(owner, L"Local\\RoyPinkyLabProbeWriterV1") != 0);
    wchar_t v1[96], v2[96], raw2[96];
    const auto pid = static_cast<unsigned long>(GetCurrentProcessId());
    std::swprintf(v1, 96, L"Local\\RoyPinkyLabProbeTest%lu_V1", pid);
    std::swprintf(v2, 96, L"Local\\RoyPinkyLabProbeTest%lu_V2", pid);
    std::swprintf(raw2, 96, L"Local\\RoyPinkyLabProbeTest%lu_Unpublished", pid);
    const char* error = nullptr;
    HANDLE probe{};
    // An old driver: 8104 B without a header, holding an old probe's command word.
    HANDLE old = CreateFileMappingW(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE, 0, 8104, v1);
    CHECK(old);
    auto* oldView = static_cast<LONG64*>(MapViewOfFile(old, FILE_MAP_ALL_ACCESS, 0, 0, 8104));
    CHECK(oldView);
    *oldView = stamp(request(5, 0, 3, ReplayOpen), 1000);
    CHECK(!openClient(v2, probe, error) && !probe);
    CHECK(!openClient(v1, probe, error) && !probe && std::strstr(error, "Incompatible"));
    CHECK(*oldView == stamp(request(5, 0, 3, ReplayOpen), 1000)); // nothing written
    // A V2-sized channel whose header was never published is rejected as well.
    HANDLE blank = CreateFileMappingW(INVALID_HANDLE_VALUE, nullptr, PAGE_READWRITE, 0, sizeof(Link), raw2);
    CHECK(blank && !openClient(raw2, probe, error));
    CloseHandle(blank);
    // A new driver: a second one cannot take the name, an old probe cannot open it by its own name.
    HANDLE server{}, second{};
    Link* s = createServer(v2, server);
    CHECK(s && s->version == version && s->bytes == sizeof(Link));
    CHECK(!createServer(v2, second) && !second);
    UnmapViewOfFile(oldView);
    CloseHandle(old);
    CHECK(!OpenFileMappingW(FILE_MAP_ALL_ACCESS, FALSE, v1));
    // V2 with V2: four hand and range streams arrive in their own boxes through a second view.
    Link* c = openClient(v2, probe, error);
    CHECK(c && c != s && probe);
    for (unsigned hand = 0; hand < 2; ++hand) {
        s->lease = stamp(request(9, hand, 3, Observe), 2000);
        for (unsigned r = 0; r < 2; ++r) {
            Pose raw{}, sent{};
            fill(raw, float(hand*2 + r + 1) / 100);
            fill(sent, -float(hand*2 + r + 1) / 100);
            Trial t{};
            t.sample(s, 2000, 100 + hand*2 + r, hand, r, raw, sent);
        }
    }
    for (unsigned i = 0; i < 4; ++i) {
        CHECK(InterlockedCompareExchange(&c->box[i].ready, 1, 1) == 1);
        const Frame& f = c->box[i].frame;
        CHECK(f.handle == 100 + i && f.request == request(9, i / 2, 3, Observe) && f.serial == 1);
        for (int j = 0; j < 31; ++j)
            CHECK(f.raw[j].position.v[0] == float(i + 1) / 100 && f.sent[j].position.v[0] == -float(i + 1) / 100);
    }
    UnmapViewOfFile(c);
    CloseHandle(probe);
    UnmapViewOfFile(s);
    CloseHandle(server);
}

// PINKY_WIP: simultaneously produce distinct range snapshots and verify the full hand-off.
void stress() {
    Link link{};
    const unsigned req = request(11, 1, 3, Observe);
    link.lease = stamp(req, 100);
    constexpr unsigned count = 10000;
    auto writer = [&](unsigned r) {
        Pose raw{}, sent{};
        Trial trial{};
        auto& box = link.box[2+r];
        for (unsigned i=1; i<=count; ++i) {
            while (InterlockedCompareExchange(&box.ready,0,0)) std::this_thread::yield();
            fill(raw, (r ? -1.f : 1.f) * i / count);
            fill(sent, -raw[0].position.v[0]);
            trial.sample(&link,100,55,1,r,raw,sent);
        }
    };
    std::thread w0(writer,0), w1(writer,1);
    const auto timeout = GetTickCount64() + 10000;
    for (unsigned i=1; i<=count; ++i) for (unsigned r=0; r<2; ++r) {
        auto& box = link.box[2+r];
        while (!InterlockedCompareExchange(&box.ready,1,1)) {
            CHECK(GetTickCount64() < timeout);
            std::this_thread::yield();
        }
        Frame f = box.frame;
        InterlockedExchange(&box.ready,0);
        CHECK(f.serial == i && f.request == req && !f.applied);
        for (int j=0; j<31; ++j) {
            CHECK(f.raw[j].position.v[0] == (r ? -1.f : 1.f) * i / count);
            CHECK(f.sent[j].position.v[0] == -f.raw[j].position.v[0]);
        }
    }
    w0.join();
    w1.join();
}
} // namespace
int main() {
    example();
    refusal();
    lapse();
    compat();
    stress();
    std::puts("PASS: lease, scope, isolation, invalid input, reset, refusal count, "
              "lease lapse 249-750 ms (same/new id, one range, tick wrap), V1/V2 separation, "
              "20000 concurrent frame transfers");
}
