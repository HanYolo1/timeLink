// The texture uploads' copies on their own threads (gpu/vk/upload_copies.h). Built and run by tests/test_upload_copies.py
#include <atomic>
#include <chrono>
#include <cstdio>
#include <cstring>
#include <vector>

#include "../gpu/vk/upload_copies.h"

using mkwvk::UploadCopies;
static int failures;
static void check(bool ok, const char* what) {
    if (!ok) std::printf("FAIL: %s\n", what), failures++;
}
int main() {
    check(UploadCopies::workers_for(16, -1) == 5 && UploadCopies::workers_for(8, -1) == 2 && UploadCopies::workers_for(4, -1) == 0 &&
              UploadCopies::workers_for(0, -1) == 0, "the workers by processor");
    check(UploadCopies::workers_for(16, 0) == 0 && UploadCopies::workers_for(4, 3) == 3 && UploadCopies::workers_for(16, 999) == 16,
          "the workers asked for");
    // (never destroyed: its threads are detached, as the renderer's)
    UploadCopies& c = *new UploadCopies;
    check(!c.on(), "on before it is started");
    c.start(3);
    c.wait();   // (nothing added: back at once)
    std::vector<uint8_t> from(1 << 22), to(1 << 22);
    for (size_t i = 0; i < from.size(); i++) from[i] = (uint8_t)(i * 31 + (i >> 9));
    for (int round = 0; round < 300; round++) {
        std::memset(to.data(), 0, to.size());
        const size_t piece = 1 << 16;
        for (size_t at = 0; at < from.size(); at += piece)
            c.add([&, at] { std::memcpy(to.data() + at, from.data() + at, piece); }, piece);
        c.wait();
        if (c.pending() || std::memcmp(to.data(), from.data(), to.size())) { check(false, "a copy is not done when wait returns"); break; }
    }
    uint64_t copies = 0, bytes = 0;
    c.take_counts(&copies, &bytes);
    check(copies == 300 * 64 && bytes == 300ull << 22, "the counts");
    c.take_counts(&copies, &bytes);
    check(!copies && !bytes, "the counts do not start again");
    // (a copy a worker has begun is waited for, with the queue empty)
    std::atomic<bool> begun{false}, done{false};
    c.add([&] { begun = true; std::this_thread::sleep_for(std::chrono::milliseconds(50)); done = true; }, 1);
    while (!begun) std::this_thread::yield();
    c.wait();
    check(done, "a copy under way is not waited for");
    std::printf(failures ? "%d failed\n" : "upload copies: all pass\n", failures);
    return failures != 0;
}
