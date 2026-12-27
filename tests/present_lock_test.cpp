// When frame generation's presents move to a queue of their own (gpu/vk/present_lock.h). Built and run by tests/test_present_lock.py
#include <cstdio>

#include "../gpu/vk/present_lock.h"

using mkwvk::PresentLock;
static int failures;
static void check(bool ok, const char* what) {
    if (!ok) std::printf("FAIL: %s\n", what), failures++;
}
struct Run {
    PresentLock lock;
    int64_t now = 1000000000, waited = 0;
    int moves = 0;
    void presents(int n, int64_t apart, int64_t wait) {
        for (int i = 0; i < n; i++) now += apart, waited += wait, moves += lock.note(now, waited);
    }
};
int main() {
    {   // (the logs' 2x: ~50 fps, 100 shown a second, 5 ms a game frame waited)
        Run r;
        r.presents(400, 10000000, 2500000);
        check(r.moves == 1 && r.lock.moved(), "5 ms a frame waited at 2x does not move the presents once");
        check(r.lock.share() == 25, "the share told is not the window's");
    }
    {   // (a healthy 2x: 60 fps, 0.3 ms a frame)
        Run r;
        r.presents(5000, 8333333, 150000);
        check(!r.moves, "a short wait moves the presents");
    }
    {   // (one bad window between good ones, again and again)
        Run r;
        r.presents(1, 8333333, 0);
        for (int i = 0; i < 10; i++) r.presents(120, 8333333, 3000000), r.presents(120, 8333333, 0);
        check(!r.moves, "a single bad window moves the presents");
    }
    {   // (a load without presents: the wait since the last one counts for nothing)
        Run r;
        r.presents(100, 8333333, 0);
        r.presents(1, 60000000000ll, 50000000000ll);
        r.presents(1000, 8333333, 0);
        check(!r.moves, "a load moves the presents");
    }
    {   // (reset: learned again)
        Run r;
        r.presents(400, 10000000, 2500000);
        r.lock.reset();
        check(!r.lock.moved(), "a reset keeps the presents moved");
        r.presents(400, 10000000, 2500000);
        check(r.moves == 2, "not learned again after a reset");
    }
    std::printf(failures ? "%d failed\n" : "present lock: all pass\n", failures);
    return failures != 0;
}
