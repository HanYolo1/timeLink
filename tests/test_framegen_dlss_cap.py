"""The Frame generation row stops at DLSS Frame Generation's runtime while DLSS FG makes the frames.

NGX tells the most frames its runtime makes between two of the game's (MultiFrameCountMax: 5 on an RTX 50's, 1 on an
RTX 40's). Past it NGX was asked for no set at all (vk_dlss.cpp dlss_fg_frames: FG_SKIP_TOO_MANY) and the renderer's own
frame generation made every frame, with DLSS FG chosen: 7x and 8x on an RTX 50 were never DLSS FG. Now the fixed
multiplier frame generation runs at, framegen_now (gpu/vk/vk_framegen.cpp), is the row's, but at most the runtime's most
+ 1 while DLSS FG makes the frames; Off and Auto as they are; a saved value past it is kept (another engine runs it) and
is shown and run as that top.

The real framegen_capped is compiled and run: 6x at most on a runtime that makes 5, 2x on one that makes 1, the row's
value while the most is not known (0: NGX not asked yet, or another engine). The text checks: vk_dlss.cpp's
dlss_fg_most gives the runtime's most only while DLSS-G is asked for and can run, from a temporal Upscaler's inputs (0 in a
build without it);
multiplier(), swapchain_framegen(), swapchain_dlssg(), create_swapchain's set_too_big and present_image's swapchain key
take framegen_now(); the row shows the capped value and its arrows step from it, up to the top (past it round to Off, as
past 8x); the control bridge's value is set as asked. At Auto the row names who makes its frames. Auto is 2x by DLSS FG where
that makes them and the display has room for twice the game's frames (framegen_asked, framegen_has_room), else as it was.

    python -I -B tests/test_framegen_dlss_cap.py [--cxx g++]
"""
import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))   # (python -I leaves the check's own folder off the path)
from srccut import between, block  # noqa: E402

RUN_ALL_ARGS = ["--cxx", "{cxx}"]
ROOT = Path(__file__).resolve().parents[1]

STUBS = r"""
#include <algorithm>
#include <atomic>
#include <cstdlib>
#include "fps_stats.h"
struct { int framegen = 1, fps_cap = 0; } opts;
struct { std::atomic<int> dlss_taken_mhz{0}; } fg;
int most_now = 0, hz = 120000;
int dlss_fg_most() { return most_now; }
int display_refresh_mhz() { return hz; }
using namespace mkwvk;
"""

MAIN = r"""
#include <cstdio>
static int failures = 0;
#define CHECK(c) do { if (!(c)) { std::printf("FAIL line %d: %s\n", __LINE__, #c); failures++; } } while (0)
int main() {
    /* an RTX 50's runtime: 5 made frames at most, so 6x */
    CHECK(framegen_capped(8, 5) == 6 && framegen_capped(7, 5) == 6 && framegen_capped(6, 5) == 6);
    CHECK(framegen_capped(5, 5) == 5 && framegen_capped(2, 5) == 2);
    /* an RTX 40's: 1 at most, so 2x */
    CHECK(framegen_capped(8, 1) == 2 && framegen_capped(4, 1) == 2 && framegen_capped(2, 1) == 2);
    /* not known yet, or another engine: the row's */
    CHECK(framegen_capped(8, 0) == 8 && framegen_capped(3, 0) == 3);
    /* Off and Auto as they are */
    CHECK(framegen_capped(0, 5) == 0 && framegen_capped(1, 5) == 1 && framegen_capped(1, 1) == 1);
    /* Auto by DLSS FG, 2x: twice the cap's rate (60) on the display. 119.88 Hz is 120; 60 and 100 Hz have no room, nor has one not
       known; a virtual display that says 1000 Hz has, also seen to take 120, or 90 with the GPU holding the game at 45, but not
       60 (a 60 frames a second stream: the game would be held to 30) */
    CHECK(framegen_has_room(119880, 0, 60) && framegen_has_room(240000, 0, 60) && !framegen_has_room(100000, 0, 60));
    CHECK(!framegen_has_room(60000, 0, 60) && !framegen_has_room(0, 0, 60));
    CHECK(framegen_has_room(1000000, 120000, 60) && framegen_has_room(1000000, 90000, 60) && !framegen_has_room(1000000, 60000, 60));
    /* a higher cap needs more; uncapped counts as 60 */
    CHECK(!framegen_has_room(144000, 0, 120) && framegen_has_room(240000, 0, 120) && framegen_has_room(120000, 0, 0));
    /* the row: Auto is 2x only while DLSS-G makes the frames (most_now) and there is room; the others as chosen */
    opts.framegen = 1, most_now = 5;
    CHECK(framegen_asked() == 2);
    hz = 60000;
    CHECK(framegen_asked() == 1);
    hz = 120000, most_now = 0;
    CHECK(framegen_asked() == 1);
    most_now = 5, fg.dlss_taken_mhz = 60000;
    CHECK(framegen_asked() == 1);
    fg.dlss_taken_mhz = 0;
    for (int v : {0, 2, 4}) {
        opts.framegen = v;
        CHECK(framegen_asked() == v);
    }
    if (failures) return 1;
    std::puts("PASS: DLSS FG's multiplier stops at its runtime's most + 1");
    return 0;
}
"""


def check_sources(framegen, main_cpp, dlss, menu, replay):
    mult = block(framegen, "int multiplier() {", where="gpu/vk/vk_framegen.cpp")
    assert "framegen_now()" in mult and "opts.framegen" not in mult, \
        "multiplier: frame generation runs at framegen_now(), the row's capped by DLSS FG's runtime"
    now = block(framegen, "int framegen_now() {", where="gpu/vk/vk_framegen.cpp")
    assert "framegen_capped(framegen_asked(), dlss_fg_most())" in now, "framegen_now: the row's value, capped while DLSS FG makes them"
    sf = block(main_cpp, "int swapchain_framegen() {", where="gpu/vk/vk_main.cpp")
    assert "framegen_now()" in sf and "opts.framegen" not in sf, "swapchain_framegen: the images for the capped multiplier"
    sd = block(main_cpp, "bool swapchain_dlssg() {", where="gpu/vk/vk_main.cpp")
    assert "dlss_fg_runs(framegen_now() - 1)" in sd, "swapchain_dlssg: V-Sync Auto's FIFO for DLSS-G at the capped multiplier"
    assert "(uint32_t)std::max(framegen_now(), 0) > caps.maxImageCount" in main_cpp, \
        "create_swapchain: set_too_big is the set as it runs (a saved 8x that DLSS FG makes at 6x is a set of 6)"
    key = between(replay, "const int framegen = framegen_now();", "const bool vsync_changed")
    assert "(framegen > 4 ? framegen * 256 : 0)" in key and "opts.framegen" not in key, \
        "present_image: the swapchain is made again when the multiplier as it runs changes past 4x"
    most = [b for b in dlss.split("int dlss_fg_most() {")[1:]]
    assert len(most) == 2, "vk_dlss.cpp: dlss_fg_most with NVIDIA's SDK and without it"
    real = block(dlss, "int dlss_fg_most() {\n    if (!fg_asked()", where="gpu/vk/vk_dlss.cpp")
    for part in ("fg_asked()", "dlss_why() != DLSS_OK", "!temporal_wanted()", "start_failed", "most_known"):
        assert part in real, "dlss_fg_most: " + part
    inputs = block(dlss, "void dlss_fg_inputs(VkCommandBuffer cmd, const TemporalFrame& f", where="gpu/vk/vk_dlss.cpp")
    assert "if (framegen_now() < 2)" in inputs, "dlss_fg_inputs: Auto by DLSS FG gives it inputs too"
    record = framegen[framegen.index("bool framegen_record("):]
    assert "const bool auto_rate = framegen_now() == 1;" in record, "framegen_record: Auto by DLSS FG is a fixed 2x"
    assert "int dlss_fg_most() { return 0; }" in dlss, "vk_dlss.cpp: 0 in a build without NVIDIA's SDK"
    frames = block(dlss, "int dlss_fg_frames(VkCommandBuffer cmd,", where="gpu/vk/vk_dlss.cpp")
    too_many = frames[frames.index("if ((unsigned)count > g.most) {"):]
    assert too_many.index("if (!temporal_wanted()) return g.no_inputs++, skip(FG_SKIP_INPUTS);") < \
        too_many.index("skip(FG_SKIP_TOO_MANY)"), \
        "dlss_fg_frames: without a temporal Upscaler (no cap) the reason is the inputs, not the runtime's most"
    tx = block(menu, "const char* tx_framegen(int v) {", where="gpu/vk/vk_menu.cpp")
    assert "framegen_capped(v, dlss_fg_most())" in tx, "tx_framegen: a saved value past the top shows as the top"
    assert "framegen_maker()" in tx and '"Auto (FSR 3.1 FG)"' in tx and '"Auto (Built-in FG)"' in tx and '"Auto (DLSS FG)"' in tx, \
        "tx_framegen: Auto names who makes its frames"
    row = block(menu, "void set_row(Row& r, int v, int dir, bool keep = true) {", where="gpu/vk/vk_menu.cpp")
    assert "if (r.value == &opts.framegen && dir && v == *r.value + dir * r.step) {" in row and \
        "framegen_capped(*r.value, most)" in row and \
        "top = framegen_capped(r.hi, most)" in row, "set_row: Frame generation's arrows step from the value shown, up to DLSS FG's top"
    bridge = block(menu, "int menu_setting_set(", where="gpu/vk/vk_menu.cpp")
    assert "r.value == &opts.framegen ? 0 :" in bridge, "menu_setting_set: Frame generation's value as asked, not an arrow's step"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cxx", default="g++")
    a = p.parse_args()
    vk = ROOT / "gpu" / "vk"
    framegen = (vk / "vk_framegen.cpp").read_text(encoding="utf-8")
    main_cpp = (vk / "vk_main.cpp").read_text(encoding="utf-8")
    dlss = (vk / "vk_dlss.cpp").read_text(encoding="utf-8")
    menu = (vk / "vk_menu.cpp").read_text(encoding="utf-8")
    replay = (vk / "vk_replay.cpp").read_text(encoding="utf-8")
    fixture = STUBS + "\n".join(block(framegen, m, where="gpu/vk/vk_framegen.cpp") for m in (
        "int framegen_capped(", "bool framegen_has_room(", "int framegen_asked() {")) + MAIN
    check_sources(framegen, main_cpp, dlss, menu, replay)
    with tempfile.TemporaryDirectory(prefix="framegen-dlss-cap-") as tmp:
        cpp = Path(tmp) / "fixture.cpp"
        exe = Path(tmp) / "fixture"
        cpp.write_text(fixture, encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", "-I", str(vk), str(cpp), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True)


if __name__ == "__main__":
    main()
