// (timelink) What the GPU's time of a frame goes to (vk_replay.cpp, one log line every 600 presents), apart from Vulkan so that
// tests/gpu_split_test.cpp can run it.
//
// "GPU time a frame" adds up each recording from its first command to its last, whatever lies between recordings. An RTX 5070 Ti at
// 4K DLAA with DLSS Frame Gen 2x said 12 to 15 ms there and still fell under 60 fps: its frames took that time and ~3.7 ms more,
// and no line said whether the GPU was idle in them, or busy with work nobody timed. This tells the game's recordings from frame
// generation's, overlaps counted once, and gives the time between recordings, when the queue had nothing of theirs to do.
#pragma once

#include <algorithm>
#include <cstdint>

namespace gpu_split {

enum Kind { kGame, kFrameGen, kKinds };

/// Gaps longer than this are a load or a pause, not part of a frame
inline constexpr int64_t kPause = 50000000;

struct Totals {
    int64_t busy[kKinds] = {};
    int64_t gap = 0, longest_gap = 0;          // (between two recordings of one queue)
    int64_t gap_after[kKinds] = {};            // (the same, by what ran before the gap)
};

/// One queue's recordings, added in the order they were submitted, as GPU times in nanoseconds
class Queue {
public:
    void add(Kind kind, int64_t begin, int64_t end) {
        if (end <= begin) return;
        if (!last_end_ || begin - last_end_ > kPause || last_end_ - end > kPause) {   // (the first, after a pause, or a clock begun again)
            t_.busy[kind] += end - begin;
        } else {
            const int64_t gap = begin - last_end_;
            if (gap > 0) {
                t_.gap += gap, t_.gap_after[last_] += gap;
                t_.longest_gap = std::max(t_.longest_gap, gap);
            }
            // (a recording's first timestamp can be taken while the one before still runs: that part is the other's)
            t_.busy[kind] += std::max<int64_t>(0, end - std::max(begin, last_end_));
            if (end <= last_end_) return;
        }
        last_end_ = end, last_ = kind;
    }
    /// The totals since the last call
    Totals take() {
        const Totals t = t_;
        t_ = {};
        return t;
    }

private:
    Totals t_;
    int64_t last_end_ = 0;
    Kind last_ = kGame;
};

}   // namespace gpu_split
