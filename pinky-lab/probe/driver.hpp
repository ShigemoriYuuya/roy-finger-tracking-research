// PINKY_WIP: included only in an exported Baseline copy in out/. Windows x64 only.
#pragma once
#include "channel.hpp"

namespace lab {
inline HANDLE mappingHandle = nullptr;
inline Link* link = nullptr;

// PINKY_WIP: publishes the V2 header before hooks are enabled. A second lab driver gets no channel.
inline void start() noexcept {
    if (!link) link = createServer(mapping, mappingHandle);
}
inline void stop() noexcept {
    if (link) UnmapViewOfFile(link);
    if (mappingHandle) CloseHandle(mappingHandle);
    link = nullptr;
    mappingHandle = nullptr;
}

inline int explicitHand(const char* path) noexcept {
    if (path && !std::strcmp(path, "/skeleton/hand/left")) return 0;
    if (path && !std::strcmp(path, "/skeleton/hand/right")) return 1;
    return -1;
}

// PINKY_WIP: record only creation-time grip limits, never per-frame logging.
inline void grip(int hand, const Bone* bones, unsigned count, void (*log)(const char*)) noexcept {
    if (hand < 0) return;
    char buf[256];
    std::snprintf(buf, sizeof buf, "[PinkyLab] side=%d grip count=%u present=%d\n",
                  hand, count, bones != nullptr);
    log(buf);
    if (!bones || count != 31) return;
    for (int i : {0,1,16,17,18,19,20,21,22,23,24,25,29,30}) {
        const auto& p = bones[i].position.v;
        const auto& q = bones[i].orientation;
        std::snprintf(buf, sizeof buf,
            "[PinkyLab] side=%d grip[%d] xyz=%.8g,%.8g,%.8g wxyz=%.8g,%.8g,%.8g,%.8g\n",
            hand,i,p[0],p[1],p[2],q.w,q.x,q.y,q.z);
        log(buf);
    }
}
} // namespace lab
