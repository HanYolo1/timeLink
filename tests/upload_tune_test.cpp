// The idle staging arenas kept and a big copy's threads (gpu/vk/upload_tune.h). Built and run by tests/test_upload_tune.py
#include <cstdio>

#include "../gpu/vk/upload_tune.h"

using namespace upload_tune;
static int failures;
static void check(bool ok, const char* what) {
    if (!ok) std::printf("FAIL: %s\n", what), failures++;
}
int main() {
    constexpr uint64_t M = 1ull << 20, A = 64 * M;
    const ArenaRule roomy{A, 256 * M, true, 0}, small{A, 64 * M, false, 30000};
    check(arena_goes(roomy, 128 * M, 0, 0), "an arena over the ordinary size is kept");
    check(!arena_goes(roomy, A, 192 * M, 3600000), "a kept arena goes with age on a card with room");
    check(!arena_goes(roomy, A, 256 * M, 100), "one past the kept ones goes between two frames of a load");
    check(arena_goes(roomy, A, 256 * M, kBurstMs), "one past the kept ones never goes");
    check(arena_goes(small, A, A, 0), "a small card keeps more than it did");
    check(!arena_goes(small, A, 0, 29999) && arena_goes(small, A, 0, 30000), "a small card's idle time changed");
    check(copy_threads(8 * M - 1, 16) == 1 && copy_threads(8 * M, 16) == 2, "where a copy is shared out");
    check(copy_threads(57 * M, 16) == 4 && copy_threads(57 * M, 4) == 2 && copy_threads(57 * M, 1) == 1 && copy_threads(57 * M, 0) == 1,
          "a copy's threads");
    std::printf(failures ? "%d failed\n" : "upload tune: all pass\n", failures);
    return failures != 0;
}
