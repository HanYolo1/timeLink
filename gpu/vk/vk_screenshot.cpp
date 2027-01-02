// (timelink) The player's screenshots: vk_screenshot.h says what they are and how they keep out of the game's way.
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <cstdio>
#include <ctime>
#include <deque>
#include <memory>
#include <mutex>
#include <string>
#include <thread>
#include <vector>

#include "png_encode.h"
#include "vk_menu.h"
#include "vk_paths.h"
#include "vk_screenshot.h"
#include "vk_texture.h"
#include "vk_work.h"   // (after the others: counts the commands that do GPU work, for full_barrier)


namespace mkwvk {
namespace {

constexpr size_t kMost = 3;   // (being taken or saved at once: about 100 MB each at 4K with HDR, until written)

struct Shot {
    std::string (*folder)() = nullptr;
    std::time_t when = 0;
    uint32_t w = 0, h = 0;   // (the most it has room for: the window as it was asked)
    float white = 200;       // (the HDR paper white, for the SDR picture of a Native one)
    VkImage image = VK_NULL_HANDLE;   // (the SDR picture: the game's image can be another format or size, so it is blitted here)
    VmaAllocation image_alloc = nullptr;
    struct Readback {
        VkBuffer buf = VK_NULL_HANDLE;
        VmaAllocation alloc = nullptr;
        void* map = nullptr;
        bool used = false;
    } sdr, hdr;
    // (under mu from here)
    VkFence done = VK_NULL_HANDLE;
    uint32_t pw = 0, ph = 0;   // (the picture's size)
    bool hdr_saved = false;    // (the HDR10 picture was copied as well)
    enum { Waiting, Copying, Copied, Failed } step = Waiting;
};
using ShotRef = std::shared_ptr<Shot>;

std::mutex mu;
std::condition_variable cv;
std::deque<ShotRef> waiting, copying;   // (mu)
std::atomic<int> to_record{0}, to_collect{0};   // (their sizes: all a present reads while there is nothing to do)
std::atomic<int> busy{0};
std::mutex note_mu;
ScreenshotNote note;                    // (note_mu)
std::atomic<int64_t> note_at{0};

void say(ScreenshotState state, std::string file = "") {
    std::lock_guard lk(note_mu);
    note = {state, prof_now(), std::move(file)};
    note_at = note.at;
}

bool make_buffers(Shot& s, bool hdr) {
    if (!s.w || !s.h) return false;
    const uint64_t bytes = (uint64_t)s.w * s.h * 4;
    VkImageCreateInfo ci{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
    ci.imageType = VK_IMAGE_TYPE_2D;
    ci.format = VK_FORMAT_R8G8B8A8_UNORM;
    ci.extent = {s.w, s.h, 1};
    ci.mipLevels = ci.arrayLayers = 1;
    ci.samples = VK_SAMPLE_COUNT_1_BIT;
    ci.usage = VK_IMAGE_USAGE_TRANSFER_DST_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT;
    // (memory objects of their own: all of it goes back to the system after)
    return create_image(ci, s.image, s.image_alloc, true) &&
           create_buffer_cached(bytes, VK_BUFFER_USAGE_TRANSFER_DST_BIT, s.sdr.buf, s.sdr.alloc, &s.sdr.map, true) && s.sdr.map &&
           (!hdr || (create_buffer_cached(bytes, VK_BUFFER_USAGE_TRANSFER_DST_BIT, s.hdr.buf, s.hdr.alloc, &s.hdr.map, true) && s.hdr.map));
}
void drop_buffers(Shot& s) {
    if (s.image) destroy_image(s.image, s.image_alloc);
    for (Shot::Readback* r : {&s.sdr, &s.hdr})
        if (r->buf) destroy_buffer(r->buf, r->alloc);
    s.image = VK_NULL_HANDLE, s.sdr = s.hdr = {};
}

bool exists(const std::string& path) { return GetFileAttributesA(path.c_str()) != INVALID_FILE_ATTRIBUTES; }
/// The file whole or not at all: written beside itself first, then renamed
bool write_file(const std::string& path, const std::vector<uint8_t>& bytes) {
    const std::string part = path + ".part";
    FILE* f = std::fopen(part.c_str(), "wb");
    if (!f) return false;
    bool ok = std::fwrite(bytes.data(), 1, bytes.size(), f) == bytes.size();
    ok = std::fclose(f) == 0 && ok;
    ok = ok && std::rename(part.c_str(), path.c_str()) == 0;
    if (!ok) std::remove(part.c_str());
    return ok;
}
/// A name no screenshot has, by its time: "timeLink 2026-12-31 23-59-59", then with -2, -3 ... in the same second
std::string free_name(const std::string& dir, std::time_t when) {
    static std::mutex names_mu;
    static std::string last;
    static int count = 1;
    std::lock_guard lk(names_mu);
    std::tm tm{};
#ifdef _WIN32
    localtime_s(&tm, &when);
#else
    localtime_r(&when, &tm);
#endif
    char stamp[64];
    std::strftime(stamp, sizeof stamp, "timeLink %Y-%m-%d %H-%M-%S", &tm);
    count = last == stamp ? count + 1 : 1, last = stamp;
    for (;; count++) {
        const std::string name = count > 1 ? last + "-" + std::to_string(count) : last;
        if (!exists(dir + name + ".png") && !exists(dir + name + " HDR.png")) return name;
    }
}

ScreenshotState save(Shot& s, std::string* file) {
    std::string dir = s.folder ? s.folder() : "";
    if (dir.empty()) return ScreenshotState::NoFolder;
    dir += "/";
    const std::string name = free_name(dir, s.when);
    const auto at = [&](const Shot::Readback& r, uint32_t y) { return (const uint8_t*)r.map + (size_t)y * s.pw * 4; };
    for (const Shot::Readback* r : {&s.sdr, &s.hdr})
        if (r->used) invalidate_mapped(r->alloc, (uint64_t)s.pw * s.ph * 4);   // (non-coherent host memory: what the GPU wrote)
    bool ok;
    if (s.sdr.used) {
        ok = write_file(dir + name + ".png", png_encode::encode(s.pw, s.ph, false, [&](uint32_t y, uint8_t* to) {
            const uint8_t* q = at(s.sdr, y);
            for (uint32_t x = 0; x < s.pw; x++, q += 4, to += 3) to[0] = q[0], to[1] = q[1], to[2] = q[2];
        }));
    } else {   // (Native HDR: there is no SDR picture but the one made from it)
        const png_encode::ToSdr sdr(s.white);
        ok = write_file(dir + name + ".png", png_encode::encode(s.pw, s.ph, false, [&](uint32_t y, uint8_t* to) {
            const uint32_t* q = (const uint32_t*)at(s.hdr, y);
            for (uint32_t x = 0; x < s.pw; x++, to += 3) sdr.pixel(q[x], to);
        }));
    }
    if (ok && s.hdr.used)
        ok = write_file(dir + name + " HDR.png", png_encode::encode(s.pw, s.ph, true, [&](uint32_t y, uint8_t* to) {
            const uint32_t* q = (const uint32_t*)at(s.hdr, y);
            for (uint32_t x = 0; x < s.pw; x++)
                for (int k = 0; k < 3; k++, to += 2) {
                    const uint32_t c = q[x] >> (10 * k) & 1023, v = c << 6 | c >> 4;
                    to[0] = (uint8_t)(v >> 8), to[1] = (uint8_t)v;
                }
        }));
    *file = name + ".png";
    return ok ? ScreenshotState::Saved : ScreenshotState::NotWritten;
}

/// The screenshot's own thread, from the press to the file
void run(const ShotRef& s, bool hdr) {
    SetThreadDescription(GetCurrentThread(), L"mkw_vk screenshot");
    SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_BELOW_NORMAL);   // (the game's threads first)
    ScreenshotState state = ScreenshotState::NoMemory;
    std::string file;
    const int64_t t0 = prof_now();
    if (make_buffers(*s, hdr)) {
        std::unique_lock lk(mu);
        waiting.push_back(s), to_record = (int)waiting.size();
        // (no frame in 5 s: the window hidden, or a loading screen that shows none. Once the copy is recorded its buffers are the
        // GPU's until a present has seen its fence, however long that takes)
        if (!cv.wait_for(lk, std::chrono::seconds(5), [&] { return s->step != Shot::Waiting; })) {
            std::erase(waiting, s), to_record = (int)waiting.size();
            s->step = Shot::Failed;
        }
        cv.wait(lk, [&] { return s->step >= Shot::Copied; });
        const bool copied = s->step == Shot::Copied;
        lk.unlock();
        state = ScreenshotState::NoFrame;
        if (copied) {
            try {
                state = save(*s, &file);
            } catch (const std::exception&) {   // (std::bad_alloc)
                state = ScreenshotState::NoMemory;
            }
        }
    }
    drop_buffers(*s);
    if (state == ScreenshotState::Saved)   // (the name alone: the folder's path has the user's name in it)
        logf("vk: screenshot %s saved, %ux%u%s, %.0f ms after it was asked for", file.c_str(), s->pw, s->ph,
             s->hdr_saved ? ", and its HDR picture" : "", (prof_now() - t0) / 1e6);
    else logf("vk: screenshot not saved (%d)", (int)state);
    say(state, file);
    busy--;
}

}  // namespace

bool screenshot_take(std::string (*folder)()) {
    if (!dev.swap_extent.width || !dev.swap_extent.height) {
        say(ScreenshotState::NoFrame);
        return false;
    }
    if (busy.fetch_add(1) >= (int)kMost) {
        busy--;
        say(ScreenshotState::Busy);
        return false;
    }
    auto s = std::make_shared<Shot>();
    s->folder = folder, s->when = std::time(nullptr);
    s->w = dev.swap_extent.width, s->h = dev.swap_extent.height, s->white = (float)std::clamp(opts.hdr_white, 80, 500);
    say(ScreenshotState::Saving);
    try {
        std::thread(run, s, dev.hdr).detach();
    } catch (const std::exception&) {
        busy--;
        say(ScreenshotState::NoMemory);
        return false;
    }
    return true;
}

void screenshot_record(VkCommandBuffer cmd, VkFence done, VkImage src, uint32_t sw, uint32_t sh, const int crop[4], VkImage scaled,
                       VkImage hdr, bool pq, PresentRect rect) {
    if (!to_record.load(std::memory_order_acquire)) return;
    std::unique_lock lk(mu);
    if (waiting.empty()) return;
    const ShotRef s = waiting.front();
    waiting.pop_front(), to_record = (int)waiting.size();
    const PresentSourceRect from = scaled ? PresentSourceRect{0, 0, rect.w, rect.h} : present_source_rect(sw, sh, crop);
    // (a window made larger since, HDR turned on since, or no picture: not taken, rather than a wrong one)
    if (!rect.w || !rect.h || rect.w > s->w || rect.h > s->h || !from.w || !from.h || (pq && (!hdr || !s->hdr.buf))) {
        s->step = Shot::Failed;
        cv.notify_all();
        return;
    }
    full_barrier(cmd, "barrier (screenshot)");   // (after the passes that made the pictures)
    VkBufferImageCopy c{};
    c.imageSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
    c.imageExtent = {rect.w, rect.h, 1};
    if (!pq) {
        VkImageMemoryBarrier2 b{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER_2};
        b.srcStageMask = VK_PIPELINE_STAGE_2_ALL_TRANSFER_BIT;
        b.dstStageMask = VK_PIPELINE_STAGE_2_ALL_TRANSFER_BIT;
        b.dstAccessMask = VK_ACCESS_2_TRANSFER_WRITE_BIT;
        b.newLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;
        b.srcQueueFamilyIndex = b.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
        b.image = s->image;
        b.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
        VkDependencyInfo d{VK_STRUCTURE_TYPE_DEPENDENCY_INFO};
        d.imageMemoryBarrierCount = 1;
        d.pImageMemoryBarriers = &b;
        vkCmdPipelineBarrier2(cmd, &d);
        VkImageBlit blit{};
        blit.srcSubresource = blit.dstSubresource = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1};
        blit.srcOffsets[0] = {(int)from.x, (int)from.y, 0};
        blit.srcOffsets[1] = {(int)(from.x + from.w), (int)(from.y + from.h), 1};
        blit.dstOffsets[1] = {(int)rect.w, (int)rect.h, 1};
        vkCmdBlitImage(cmd, scaled ? scaled : src, VK_IMAGE_LAYOUT_GENERAL, s->image, VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL, 1, &blit,
                       VK_FILTER_LINEAR);   // (as the window's own copy: blit_crop_to_rect)
        b.srcAccessMask = VK_ACCESS_2_TRANSFER_WRITE_BIT;
        b.dstAccessMask = VK_ACCESS_2_TRANSFER_READ_BIT;
        b.oldLayout = VK_IMAGE_LAYOUT_TRANSFER_DST_OPTIMAL;
        b.newLayout = VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL;
        vkCmdPipelineBarrier2(cmd, &d);
        vkCmdCopyImageToBuffer(cmd, s->image, VK_IMAGE_LAYOUT_TRANSFER_SRC_OPTIMAL, s->sdr.buf, 1, &c);
        s->sdr.used = true;
    }
    if (hdr && s->hdr.buf) {
        vkCmdCopyImageToBuffer(cmd, hdr, VK_IMAGE_LAYOUT_GENERAL, s->hdr.buf, 1, &c);
        s->hdr.used = s->hdr_saved = true;
    }
    VkMemoryBarrier2 m{VK_STRUCTURE_TYPE_MEMORY_BARRIER_2};
    m.srcStageMask = VK_PIPELINE_STAGE_2_COPY_BIT;
    m.srcAccessMask = VK_ACCESS_2_TRANSFER_WRITE_BIT;
    m.dstStageMask = VK_PIPELINE_STAGE_2_HOST_BIT;
    m.dstAccessMask = VK_ACCESS_2_HOST_READ_BIT;
    VkDependencyInfo d{VK_STRUCTURE_TYPE_DEPENDENCY_INFO};
    d.memoryBarrierCount = 1;
    d.pMemoryBarriers = &m;
    vkCmdPipelineBarrier2(cmd, &d);
    s->pw = rect.w, s->ph = rect.h, s->done = done, s->step = Shot::Copying;
    copying.push_back(s), to_collect = (int)copying.size();
    cv.notify_all();
}

void screenshot_collect(VkFence waited) {
    if (!to_collect.load(std::memory_order_acquire)) return;
    std::lock_guard lk(mu);
    std::erase_if(copying, [&](const ShotRef& s) {
        if ((!waited || s->done != waited) && vkGetFenceStatus(dev.device, s->done) != VK_SUCCESS) return false;
        s->step = Shot::Copied;
        return true;
    });
    to_collect = (int)copying.size();
    cv.notify_all();
}

void screenshot_abort(VkFence fence) {
    if (!to_collect.load(std::memory_order_acquire)) return;
    std::lock_guard lk(mu);
    std::erase_if(copying, [&](const ShotRef& s) {
        if (fence && s->done != fence) return false;
        s->step = Shot::Failed;
        return true;
    });
    to_collect = (int)copying.size();
    cv.notify_all();
}

void screenshot_close() {
    if (!busy.load()) return;
    const int64_t t0 = prof_now();
    while (busy.load()) {
        const int64_t waited = prof_now() - t0;
        if (waited > 5000000000ll) {
            logf("vk: screenshot: still not saved after 5 s: closing without it");
            return;
        }
        screenshot_collect(VK_NULL_HANDLE);   // (here too: the presents, which collect them, may have stopped)
        if (waited > 1000000000ll && to_record.load()) {   // (no frame comes any more: a hidden window's)
            std::lock_guard lk(mu);
            for (const ShotRef& s : waiting) s->step = Shot::Failed;
            waiting.clear(), to_record = 0;
            cv.notify_all();
        }
        std::this_thread::sleep_for(std::chrono::milliseconds(5));
    }
    logf("vk: screenshot: the close waited %.0f ms for it", (prof_now() - t0) / 1e6);
}

ScreenshotNote screenshot_note() {
    std::lock_guard lk(note_mu);
    return note;
}
bool screenshot_note_shown() {
    const int64_t at = note_at.load(std::memory_order_relaxed);
    return at && prof_now() - at < kScreenshotNoteNs;
}

}  // namespace mkwvk
