// (timeLink) The texture uploads' two rules for an area coming in (vk_texture.cpp): which idle staging arenas are kept, and how a big
// copy is shared out. Plain functions, so tests/upload_tune_test.cpp runs them.
#pragma once

#include <algorithm>
#include <cstdint>

namespace upload_tune {

/// Whether an idle staging arena (the GPU done with it) is freed. Making a 64 MB one took 7 to 30 ms of the render thread on an RTX 5070 Ti
/// (Nightlies 411 and 422), and they were all freed after 30 s without an upload, so each area load paid for 1 to 4 again. With `roomy` VRAM the
/// first `keep` bytes of them stay, and one past those goes once a load is over, not between two of its frames
struct ArenaRule {
    uint64_t most;        // (the size of an ordinary one: a bigger one goes at once)
    uint64_t keep;        // (bytes of them kept)
    bool roomy;
    int64_t idle_ms;      // (not roomy, or asked for: freed after this long unused; 0: never)
};
constexpr int64_t kBurstMs = 3000;
inline bool arena_goes(const ArenaRule& r, uint64_t size, uint64_t kept, int64_t unused_ms) {
    if (size > r.most) return true;
    if (kept + size > r.keep) return !r.roomy || unused_ms >= kBurstMs;
    return r.idle_ms && unused_ms >= r.idle_ms;
}

/// The threads a copy of n bytes takes: one under 8 MB (a thread costs more than it saves), then one for each 4 MB, at most 4 (past
/// that the writes across PCIe are the limit) and at most half the processor's
inline uint32_t copy_threads(uint64_t n, uint32_t logical) {
    if (n < (8ull << 20)) return 1;
    return (uint32_t)std::clamp<uint64_t>(n >> 22, 1, std::clamp<uint32_t>(logical / 2, 1, 4));
}

}  // namespace upload_tune
