// The player's screenshots on a real Vulkan device, without a window or the game: test_screenshot_vulkan.py compiles
// gpu/vk/vk_screenshot.cpp as it is, beside stand-ins for the headers it includes, with this file.
#include <algorithm>
#include <cmath>
#include <cstdarg>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <thread>
#include <chrono>

#include "vk_menu.h"
#include "vk_screenshot.h"
#include "vk_texture.h"

#define CHECK(x) do { if (!(x)) { std::fprintf(stderr, "FAIL %d: %s\n", __LINE__, #x); std::exit(1); } } while (0)
#define OK(x) CHECK((x) == VK_SUCCESS)

struct VmaAllocation_T { VkDeviceMemory memory; };
namespace mkwvk {
Device dev;
Options opts;
VkPhysicalDevice physical;
VkPhysicalDeviceMemoryProperties types;
std::atomic<int> alive{0};
VmaAllocation allocate(const VkMemoryRequirements& r, VkMemoryPropertyFlags flags) {
    VkMemoryAllocateInfo ai{VK_STRUCTURE_TYPE_MEMORY_ALLOCATE_INFO};
    ai.allocationSize = r.size;
    while (!(r.memoryTypeBits >> ai.memoryTypeIndex & 1) || (types.memoryTypes[ai.memoryTypeIndex].propertyFlags & flags) != flags)
        CHECK(++ai.memoryTypeIndex < types.memoryTypeCount);
    auto* a = new VmaAllocation_T;
    OK(vkAllocateMemory(dev.device, &ai, nullptr, &a->memory));
    alive++;
    return a;
}
bool create_image(const VkImageCreateInfo& ci, VkImage& image, VmaAllocation& a, bool) {
    OK(vkCreateImage(dev.device, &ci, nullptr, &image));
    VkMemoryRequirements r;
    vkGetImageMemoryRequirements(dev.device, image, &r);
    a = allocate(r, 0);
    return vkBindImageMemory(dev.device, image, a->memory, 0) == VK_SUCCESS;
}
bool create_buffer_cached(uint64_t size, VkBufferUsageFlags usage, VkBuffer& buf, VmaAllocation& a, void** map, bool) {
    VkBufferCreateInfo bi{VK_STRUCTURE_TYPE_BUFFER_CREATE_INFO};
    bi.size = size, bi.usage = usage;
    OK(vkCreateBuffer(dev.device, &bi, nullptr, &buf));
    VkMemoryRequirements r;
    vkGetBufferMemoryRequirements(dev.device, buf, &r);
    a = allocate(r, VK_MEMORY_PROPERTY_HOST_VISIBLE_BIT);
    OK(vkBindBufferMemory(dev.device, buf, a->memory, 0));
    return vkMapMemory(dev.device, a->memory, 0, VK_WHOLE_SIZE, 0, map) == VK_SUCCESS;
}
void destroy_image(VkImage image, VmaAllocation a) {
    vkDestroyImage(dev.device, image, nullptr), vkFreeMemory(dev.device, a->memory, nullptr);
    delete a, alive--;
}
void destroy_buffer(VkBuffer buf, VmaAllocation a) {
    vkDestroyBuffer(dev.device, buf, nullptr), vkFreeMemory(dev.device, a->memory, nullptr);
    delete a, alive--;
}
void invalidate_mapped(VmaAllocation a, uint64_t) {
    VkMappedMemoryRange r{VK_STRUCTURE_TYPE_MAPPED_MEMORY_RANGE, nullptr, a->memory, 0, VK_WHOLE_SIZE};
    OK(vkInvalidateMappedMemoryRanges(dev.device, 1, &r));
}
void full_barrier(VkCommandBuffer cmd, const char*) {
    VkMemoryBarrier2 m{VK_STRUCTURE_TYPE_MEMORY_BARRIER_2};
    m.srcStageMask = m.dstStageMask = VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT;
    m.srcAccessMask = VK_ACCESS_2_MEMORY_WRITE_BIT, m.dstAccessMask = VK_ACCESS_2_MEMORY_READ_BIT | VK_ACCESS_2_MEMORY_WRITE_BIT;
    VkDependencyInfo d{VK_STRUCTURE_TYPE_DEPENDENCY_INFO};
    d.memoryBarrierCount = 1, d.pMemoryBarriers = &m;
    vkCmdPipelineBarrier2(cmd, &d);
}
int64_t prof_now() {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now().time_since_epoch()).count();
}
void logf(const char* f, ...) {
    va_list a;
    va_start(a, f);
    std::vfprintf(stderr, f, a), std::fputc('\n', stderr);
    va_end(a);
}
}  // namespace mkwvk
using namespace mkwvk;

std::string out_dir;
std::string folder() { return out_dir; }
VkQueue queue;
VkCommandPool pool;
constexpr int kSlots = 3;
VkCommandBuffer cmds[kSlots];
VkFence fences[kSlots];
int slot = 0;
double worst_ms = 0;

struct Picture { VkImage image; VkBuffer from; VmaAllocation a, b; };
/// An image in GENERAL holding x, y in its pixels (rgba8), or 10-bit codes
Picture picture(uint32_t w, uint32_t h, bool ten) {
    Picture p{};
    VkImageCreateInfo ci{VK_STRUCTURE_TYPE_IMAGE_CREATE_INFO};
    ci.imageType = VK_IMAGE_TYPE_2D, ci.format = ten ? VK_FORMAT_A2B10G10R10_UNORM_PACK32 : VK_FORMAT_R8G8B8A8_UNORM;
    ci.extent = {w, h, 1}, ci.mipLevels = ci.arrayLayers = 1, ci.samples = VK_SAMPLE_COUNT_1_BIT;
    ci.usage = VK_IMAGE_USAGE_TRANSFER_DST_BIT | VK_IMAGE_USAGE_TRANSFER_SRC_BIT;
    CHECK(create_image(ci, p.image, p.a, false));
    void* map;
    CHECK(create_buffer_cached((uint64_t)w * h * 4, VK_BUFFER_USAGE_TRANSFER_SRC_BIT, p.from, p.b, &map, false));
    uint32_t* q = (uint32_t*)map;
    for (uint32_t y = 0; y < h; y++)
        for (uint32_t x = 0; x < w; x++)
            *q++ = ten ? (x & 1023) | (y & 1023) << 10 | (x + y & 1023) << 20 | 3u << 30 : (x & 255) | (y & 255) << 8 | (x + y & 255) << 16;
    VkMappedMemoryRange r{VK_STRUCTURE_TYPE_MAPPED_MEMORY_RANGE, nullptr, p.b->memory, 0, VK_WHOLE_SIZE};
    OK(vkFlushMappedMemoryRanges(dev.device, 1, &r));
    return p;
}
void upload(VkCommandBuffer cmd, const Picture& p, uint32_t w, uint32_t h) {
    VkImageMemoryBarrier2 b{VK_STRUCTURE_TYPE_IMAGE_MEMORY_BARRIER_2};
    b.srcStageMask = b.dstStageMask = VK_PIPELINE_STAGE_2_ALL_COMMANDS_BIT, b.dstAccessMask = VK_ACCESS_2_MEMORY_WRITE_BIT;
    b.newLayout = VK_IMAGE_LAYOUT_GENERAL, b.image = p.image, b.subresourceRange = {VK_IMAGE_ASPECT_COLOR_BIT, 0, 1, 0, 1};
    b.srcQueueFamilyIndex = b.dstQueueFamilyIndex = VK_QUEUE_FAMILY_IGNORED;
    VkDependencyInfo d{VK_STRUCTURE_TYPE_DEPENDENCY_INFO};
    d.imageMemoryBarrierCount = 1, d.pImageMemoryBarriers = &b;
    vkCmdPipelineBarrier2(cmd, &d);
    VkBufferImageCopy c{0, 0, 0, {VK_IMAGE_ASPECT_COLOR_BIT, 0, 0, 1}, {0, 0, 0}, {w, h, 1}};
    vkCmdCopyBufferToImage(cmd, p.from, p.image, VK_IMAGE_LAYOUT_GENERAL, 1, &c);
}
/// A present, as present_image does it
void frame(const Picture& src, uint32_t sw, uint32_t sh, const int* crop, const Picture* scaled, const Picture* hdr, bool pq, PresentRect rect) {
    slot = (slot + 1) % kSlots;
    OK(vkWaitForFences(dev.device, 1, &fences[slot], VK_TRUE, UINT64_MAX));
    const int64_t t0 = prof_now();
    screenshot_collect(fences[slot]);
    const int64_t t1 = prof_now();
    OK(vkResetFences(dev.device, 1, &fences[slot]));
    VkCommandBufferBeginInfo bi{VK_STRUCTURE_TYPE_COMMAND_BUFFER_BEGIN_INFO};
    OK(vkBeginCommandBuffer(cmds[slot], &bi));
    full_barrier(cmds[slot], "");
    upload(cmds[slot], src, sw, sh);
    if (scaled) upload(cmds[slot], *scaled, rect.w, rect.h);
    if (hdr) upload(cmds[slot], *hdr, rect.w, rect.h);
    const int64_t t2 = prof_now();
    screenshot_record(cmds[slot], fences[slot], src.image, sw, sh, crop, scaled ? scaled->image : VK_NULL_HANDLE,
                      hdr ? hdr->image : VK_NULL_HANDLE, pq, rect);
    worst_ms = std::max(worst_ms, (t1 - t0 + prof_now() - t2) / 1e6);
    OK(vkEndCommandBuffer(cmds[slot]));
    VkSubmitInfo si{VK_STRUCTURE_TYPE_SUBMIT_INFO};
    si.commandBufferCount = 1, si.pCommandBuffers = &cmds[slot];
    OK(vkQueueSubmit(queue, 1, &si, fences[slot]));
}

int main(int argc, char** argv) {
    CHECK(argc == 3);
    VkApplicationInfo app{VK_STRUCTURE_TYPE_APPLICATION_INFO};
    app.apiVersion = VK_API_VERSION_1_3;
    VkInstanceCreateInfo ic{VK_STRUCTURE_TYPE_INSTANCE_CREATE_INFO};
    ic.pApplicationInfo = &app;
    VkInstance instance;
    OK(vkCreateInstance(&ic, nullptr, &instance));
    uint32_t n = 1;
    CHECK(vkEnumeratePhysicalDevices(instance, &n, &physical) >= 0 && n);
    vkGetPhysicalDeviceMemoryProperties(physical, &types);
    const float priority = 1;
    VkDeviceQueueCreateInfo qi{VK_STRUCTURE_TYPE_DEVICE_QUEUE_CREATE_INFO};
    qi.queueCount = 1, qi.pQueuePriorities = &priority;
    VkPhysicalDeviceVulkan13Features f13{VK_STRUCTURE_TYPE_PHYSICAL_DEVICE_VULKAN_1_3_FEATURES};
    f13.synchronization2 = VK_TRUE;
    VkDeviceCreateInfo di{VK_STRUCTURE_TYPE_DEVICE_CREATE_INFO};
    di.pNext = &f13, di.queueCreateInfoCount = 1, di.pQueueCreateInfos = &qi;
    OK(vkCreateDevice(physical, &di, nullptr, &dev.device));
    vkGetDeviceQueue(dev.device, 0, 0, &queue);
    VkCommandPoolCreateInfo pi{VK_STRUCTURE_TYPE_COMMAND_POOL_CREATE_INFO};
    pi.flags = VK_COMMAND_POOL_CREATE_RESET_COMMAND_BUFFER_BIT;
    OK(vkCreateCommandPool(dev.device, &pi, nullptr, &pool));
    VkCommandBufferAllocateInfo ca{VK_STRUCTURE_TYPE_COMMAND_BUFFER_ALLOCATE_INFO, nullptr, pool, VK_COMMAND_BUFFER_LEVEL_PRIMARY, kSlots};
    OK(vkAllocateCommandBuffers(dev.device, &ca, cmds));
    VkFenceCreateInfo fi{VK_STRUCTURE_TYPE_FENCE_CREATE_INFO, nullptr, VK_FENCE_CREATE_SIGNALED_BIT};
    for (VkFence& f : fences) OK(vkCreateFence(dev.device, &fi, nullptr, &f));

    // the size asked for (the window), the picture in it with bars at its sides, the game's own larger with a crop
    const uint32_t W = (uint32_t)std::atoi(argv[2]), H = W * 9 / 16;
    const PresentRect rect{8, 0, W - 16, H};
    const int crop[4] = {5, 7, (int)rect.w, (int)rect.h};
    const Picture src = picture(W + 32, H + 32, false), scaled = picture(rect.w, rect.h, false), hdr = picture(rect.w, rect.h, true);
    dev.swap_extent = {W, H};
    const int kept = alive;
    const auto take = [&](const char* name, const Picture* sc, const Picture* hd, bool pq, PresentRect r, ScreenshotState want) {
        out_dir = std::string(argv[1]) + "/" + name;
        dev.hdr = hd != nullptr;
        CHECK(screenshot_take(folder));
        for (int i = 0; screenshot_note().state == ScreenshotState::Saving; i++) {
            CHECK(i < 20000);
            frame(src, W + 32, H + 32, crop, sc, hd, pq, r);
            std::this_thread::sleep_for(std::chrono::milliseconds(1));
        }
        CHECK(screenshot_note().state == want && screenshot_note_shown());
        while (alive != kept) std::this_thread::sleep_for(std::chrono::milliseconds(1));   // (its memory given back)
    };
    take("direct", nullptr, nullptr, false, rect, ScreenshotState::Saved);
    take("scaled", &scaled, nullptr, false, rect, ScreenshotState::Saved);
    take("expanded", &scaled, &hdr, false, rect, ScreenshotState::Saved);
    take("native", nullptr, &hdr, true, rect, ScreenshotState::Saved);
    // the window made larger between the press and the frame: none rather than a wrong one
    dev.swap_extent = {W - 64, H};
    take("larger", nullptr, nullptr, false, rect, ScreenshotState::NoFrame);
    dev.swap_extent = {W, H};
    // three at once and no more, each a file of its own
    out_dir = std::string(argv[1]) + "/burst";
    dev.hdr = false;
    CHECK(screenshot_take(folder) && screenshot_take(folder) && screenshot_take(folder) && !screenshot_take(folder));
    CHECK(screenshot_note().state == ScreenshotState::Busy);
    for (int i = 0; i < 20 || alive != kept; i++) {
        CHECK(i < 20000);
        frame(src, W + 32, H + 32, crop, nullptr, nullptr, false, rect);
        std::this_thread::sleep_for(std::chrono::milliseconds(1));
    }
    // the window closed right after the press: the picture taken by the last frame is saved with no present after it
    out_dir = std::string(argv[1]) + "/close";
    CHECK(screenshot_take(folder));
    std::this_thread::sleep_for(std::chrono::milliseconds(200));   // (its buffers made)
    frame(src, W + 32, H + 32, crop, nullptr, nullptr, false, rect);
    screenshot_close();
    CHECK(screenshot_note().state == ScreenshotState::Saved && alive == kept);
    // and with no frame to take one of, the close goes on after about a second
    CHECK(screenshot_take(folder));
    int64_t t0 = prof_now();
    screenshot_close();
    CHECK(screenshot_note().state == ScreenshotState::NoFrame && alive == kept);
    CHECK(prof_now() - t0 < 3000000000ll);
    t0 = prof_now();
    screenshot_close();   // (none: at once)
    CHECK(prof_now() - t0 < 100000000ll);
    std::this_thread::sleep_for(std::chrono::milliseconds(50));
    OK(vkDeviceWaitIdle(dev.device));
    std::printf("the presenting thread's part, at most: %.3f ms\n", worst_ms);
}
