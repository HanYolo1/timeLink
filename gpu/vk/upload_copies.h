// (timeLink) The texture uploads' copies into staging memory, made by a few threads while the render thread goes on recording. An upload's
// commands only name where in the staging the texels will be, so they can be recorded first: what matters is that every copy is done before
// the recording that reads it is submitted (wait, called by submit_recording). An area coming in copied 100 to 450 MB in one frame, 35 to
// 75 ms of the render thread (Nightlies 411 and 422, RTX 5070 Ti and 9800X3D), and no texture comes in later than it did.
// The storage read stays as it is until then: the game may reuse it only after the fence of the work that samples it, which is not
// submitted yet. A plain class, so tests/upload_copies_test.cpp runs it.
#pragma once

#include <algorithm>
#include <condition_variable>
#include <cstdint>
#include <deque>
#include <functional>
#include <mutex>
#include <thread>

namespace mkwvk {

class UploadCopies {
public:
    static constexpr uint64_t kSmall = 32 << 10;   // (a copy under this costs less than handing it over)

    /// The workers for a processor with this many logical ones (asked: RX_VK_UPLOAD_THREADS, -1 unset): none on a small one
    static unsigned workers_for(unsigned logical, int asked) {
        if (asked >= 0) return std::min(asked, 16);
        return logical < 6 ? 0 : std::min(logical / 3, 5u);
    }
    /// Before the first add. 0: nothing is taken (on() false), every copy is made where it was
    void start(unsigned workers) {
        on_ = workers > 0;
        for (unsigned i = 0; i < workers; i++) std::thread([this] { work(); }).detach();
    }
    bool on() const { return on_; }
    void add(std::function<void()> fn, uint64_t bytes) {
        {
            std::lock_guard lk(mu_);
            jobs_.push_back(std::move(fn));
            left_++, bytes_ += bytes, added_++;
        }
        some_.notify_one();
    }
    /// Every copy added so far is done when this returns; the calling thread makes those no worker has begun
    void wait() {
        std::unique_lock lk(mu_);
        while (!jobs_.empty()) run_one(lk);
        none_.wait(lk, [this] { return left_ == 0; });
    }
    bool pending() {
        std::lock_guard lk(mu_);
        return left_ != 0;
    }
    /// The copies and their bytes since the last call
    void take_counts(uint64_t* copies, uint64_t* bytes) {
        std::lock_guard lk(mu_);
        *copies = added_, *bytes = bytes_;
        added_ = bytes_ = 0;
    }

private:
    void run_one(std::unique_lock<std::mutex>& lk) {
        {
            std::function<void()> fn = std::move(jobs_.front());
            jobs_.pop_front();
            lk.unlock();
            fn();
        }
        lk.lock();
        if (--left_ == 0) none_.notify_all();
    }
    void work() {
        std::unique_lock lk(mu_);
        for (;;) {
            some_.wait(lk, [this] { return !jobs_.empty(); });
            run_one(lk);
        }
    }
    std::mutex mu_;
    std::condition_variable some_, none_;
    std::deque<std::function<void()>> jobs_;
    uint64_t left_ = 0, bytes_ = 0, added_ = 0;
    bool on_ = false;
};

}  // namespace mkwvk
