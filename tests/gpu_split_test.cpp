#include <cstdio>
#include "../gpu/vk/gpu_split.h"
using namespace gpu_split;
static int failed;
#define CHECK(x) do { if (!(x)) std::printf("FAIL line %d: %s\n", __LINE__, #x), failed++; } while (0)
int main() {
    constexpr int64_t ms = 1000000;
    {   // a frame: two recordings of the game with 1 ms between, frame generation at once after, then 3 ms of nothing
        Queue q;
        int64_t at = 500 * ms;
        q.add(kGame, at - 1, at);   // (the first has nothing before it)
        q.take();
        for (int i = 0; i < 10; i++, at += 20 * ms) {
            q.add(kGame, at, at + 6 * ms);
            q.add(kGame, at + 7 * ms, at + 13 * ms);
            q.add(kFrameGen, at + 13 * ms, at + 17 * ms);
        }
        const Totals t = q.take();
        CHECK(t.busy[kGame] == 120 * ms && t.busy[kFrameGen] == 40 * ms);
        CHECK(t.gap == (10 + 9 * 3) * ms && t.longest_gap == 3 * ms);
        CHECK(t.gap_after[kFrameGen] == 27 * ms && t.gap_after[kGame] == 10 * ms);
        const Totals none = q.take();
        CHECK(!none.busy[kGame] && !none.gap && !none.longest_gap);
    }
    {   // a start stamped while the one before still ran is counted once; one wholly inside it adds nothing
        Queue q;
        q.add(kGame, 100 * ms, 110 * ms);
        q.add(kFrameGen, 104 * ms, 113 * ms);
        q.add(kGame, 105 * ms, 112 * ms);
        q.add(kGame, 114 * ms, 115 * ms);
        const Totals t = q.take();
        CHECK(t.busy[kGame] == 11 * ms && t.busy[kFrameGen] == 3 * ms && t.gap == 1 * ms);
    }
    {   // a pause, an empty stamp and a clock begun again leave no gap behind
        Queue q;
        q.add(kGame, 100 * ms, 110 * ms);
        q.add(kGame, 900 * ms, 905 * ms);
        q.add(kGame, 906 * ms, 906 * ms);
        q.add(kGame, 1 * ms, 3 * ms);
        q.add(kGame, 4 * ms, 5 * ms);
        const Totals t = q.take();
        CHECK(t.gap == 1 * ms && t.busy[kGame] == 18 * ms);
    }
    if (!failed) std::printf("the GPU's time told apart\n");
    return failed != 0;
}
