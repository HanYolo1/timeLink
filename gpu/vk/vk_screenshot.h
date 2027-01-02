// (timelink) The player's screenshots (vk_menu.cpp: the Screenshot key and the Take a screenshot row): the game's next frame as
// the window shows it, at the window's own size, without the menu, the FPS counter or the black bars, as a PNG in Pictures/timeLink.
// With HDR on there are two: the HDR10 picture as it goes to the display, in 16 bits, and one any program shows.
// Nothing is waited for: a thread of the screenshot's own makes its buffers first, the next of the game's frames (never a made
// one) is copied into them on the GPU, and that thread reads, compresses and writes them once the copy's fence was seen
// signaled. Between screenshots it holds no memory and costs a present one atomic read.
#pragma once

#include <string>

#include "vk_internal.h"
#include "vk_present_rect.h"

namespace mkwvk {

/// A screenshot of the next game frame (menu_tick, on the presenting thread). folder: where it goes, asked on the screenshot's
/// thread; "" when there is none. False: too many are being saved already
bool screenshot_take(std::string (*folder)());

/// (present_image) this frame's picture into the first screenshot waiting for one. scaled, hdr: framegen_scale's and
/// framegen_hdr's images of rect's size, or null; src and crop: the game's own picture. pq: the game's own HDR10 (Native)
void screenshot_record(VkCommandBuffer cmd, VkFence done, VkImage src, uint32_t sw, uint32_t sh, const int crop[4], VkImage scaled,
                       VkImage hdr, bool pq, PresentRect rect);
/// (present_image, before the fence it waited for is reset) the copies the GPU has done go to their threads
void screenshot_collect(VkFence waited);
/// (present_image, if the copy's submit failed) release waiting screenshot threads instead of stalling on an unsignalled fence
void screenshot_abort(VkFence fence);
/// The window closing (mkwvk_close_asked, on the window's thread): the screenshots asked for are saved before the process ends, which
/// stops their threads. 5 s at most, and 1 s for a frame to take one of; at once when there are none
void screenshot_close();

/// How the last screenshot went, for the note on screen
enum class ScreenshotState { None, Saving, Saved, NoFolder, NoMemory, NoFrame, NotWritten, Busy };
struct ScreenshotNote {
    ScreenshotState state = ScreenshotState::None;
    int64_t at = 0;     // (prof_now, when it became so)
    std::string file;   // (Saved: the file's name)
};
ScreenshotNote screenshot_note();
/// Whether a note younger than kScreenshotNoteNs shows (each present)
bool screenshot_note_shown();
constexpr int64_t kScreenshotNoteNs = 3000000000ll;

}  // namespace mkwvk
