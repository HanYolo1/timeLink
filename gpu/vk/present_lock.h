// (timelink) When frame generation's presents move off the replay's queue (vk_replay.cpp present_out). vkQueuePresentKHR on that queue
// is made with the queue's lock held, and the replay's submits wait for it: DLSS Frame Gen 2x on an RTX 5070 Ti, streamed at 4K 120,
// had the render thread wait 5 to 10 ms a frame outside its own work, and the game at ~50 fps with the GPU half idle, against 60 without
// frame generation. A plain class over the times, so tests/present_lock_test.cpp runs it.
#pragma once

#include <cstdint>

namespace mkwvk {

/// How long the replay's submits waited for the queue's lock, over windows of presents
class PresentLock {
public:
    static constexpr int kPresents = 60;           // (a window: half a second at 120 shown a second)
    static constexpr int kWindows = 2;             // (in a row: a load or a menu opening is one)
    static constexpr int64_t kShare = 16;          // (a sixteenth of the time: 1 ms of a 60 fps frame)
    static constexpr int64_t kWindowMost = 10000000000ll;   // (longer: the game was not showing frames, nothing learned)

    /// A present made at `now` (ns), the submits having waited `waited` ns in all so far: true once, when the presents are to move
    bool note(int64_t now, int64_t waited) {
        if (moved_) return false;
        if (!since_) { start(now, waited); return false; }
        if (++presents_ < kPresents) return false;
        const int64_t span = now - since_, held = waited - waited_;
        start(now, waited);
        if (span <= 0 || span > kWindowMost || held * kShare < span) { over_ = 0; return false; }
        if (++over_ < kWindows) return false;
        share_ = (int)(held * 100 / span);
        return moved_ = true;
    }
    /// Frame generation off, or another swapchain: from the start
    void reset() { *this = PresentLock{}; }
    bool moved() const { return moved_; }
    int share() const { return share_; }           // (percent of the time, in the window that moved them)

private:
    void start(int64_t now, int64_t waited) { since_ = now, waited_ = waited, presents_ = 0; }
    int64_t since_ = 0, waited_ = 0;
    int presents_ = 0, over_ = 0, share_ = 0;
    bool moved_ = false;
};

}  // namespace mkwvk
