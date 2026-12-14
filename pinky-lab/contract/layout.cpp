// PINKY_WIP: proposed production layout only. No MMF access.
#include <cstddef>
#include <cstdint>
#include <cstdio>
#pragma pack(push,4)
struct Request {
    uint32_t magic, version, bytes, seq, session, requestedRevision, watchMask, heartbeatMs;
};
struct Slot {
    uint32_t flags, sampleId, tickMs, generation;
    float input, remapped, target, actual, ring, delayed, snr, residualDeg;
    float raw[24];
};
struct Feedback {
    uint32_t magic, version, bytes, seq, session, appliedRevision, status, availableMask;
    Slot leftWith, leftWithout, rightWith, rightWithout;
};
#pragma pack(pop)
static_assert(sizeof(Request)==32 && sizeof(Slot)==144 && sizeof(Feedback)==608);
static_assert(offsetof(Slot, raw)==48 && offsetof(Feedback, rightWithout)==464);

#define SIZE(T) std::printf(#T " %zu\n", sizeof(T))
#define AT(T, f) std::printf(#T "." #f " %zu\n", offsetof(T,f))
#define HEADER(T) AT(T,magic); AT(T,version); AT(T,bytes); AT(T,seq); AT(T,session)
int main() {
    SIZE(Request); HEADER(Request);
    AT(Request,requestedRevision); AT(Request,watchMask); AT(Request,heartbeatMs);
    SIZE(Slot); AT(Slot,flags); AT(Slot,sampleId); AT(Slot,tickMs); AT(Slot,generation);
    AT(Slot,input); AT(Slot,remapped); AT(Slot,target); AT(Slot,actual); AT(Slot,ring);
    AT(Slot,delayed); AT(Slot,snr); AT(Slot,residualDeg); AT(Slot,raw);
    AT(Slot,raw[23]);
    SIZE(Feedback); HEADER(Feedback);
    AT(Feedback,appliedRevision); AT(Feedback,status); AT(Feedback,availableMask);
    AT(Feedback,leftWith); AT(Feedback,leftWithout); AT(Feedback,rightWith); AT(Feedback,rightWithout);
}
