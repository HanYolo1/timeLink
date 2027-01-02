"""Optional: gpu/vk/vk_screenshot.cpp on a real Vulkan device, without a window or game data.

It is compiled as it is with stand-ins for the headers it includes (tests/screenshot_vulkan.cpp), and its files are read back:
the picture shown (the game's with its crop, the scaled one, HDR10's beside SDR's, Native's alone), its bars left out, a window
that grew since the press, several at once, and all memory given back. Any Vulkan 1.3 device does, Mesa's lavapipe too.
The normal CI runner skips GPU checks; selecting this check explicitly runs it.
"""
import argparse
import os
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

RUN_ALL_ARGS = ["--cxx", "{cxx}", "--headers", "{vulkan_headers}"]
# (a GPU)
RUN_ALL_SKIP = {
    "linux": "needs a Vulkan 1.3 device for offscreen transfer/readback",
    "windows": "needs a Vulkan 1.3 device for offscreen transfer/readback",
}

ROOT = Path(__file__).resolve().parents[1]
VK = ROOT / "gpu" / "vk"
sys.path.insert(0, str(ROOT / "tests"))
from test_screenshot import check, read_png  # noqa: E402

STANDINS = {
    "vk_internal.h": """#pragma once
#include <vulkan/vulkan.h>
#include <atomic>
#include <cstdint>
#include <string>
typedef struct VmaAllocation_T* VmaAllocation;
namespace mkwvk {
struct Device { VkDevice device; VkExtent2D swap_extent; bool hdr; };
extern Device dev;
bool create_image(const VkImageCreateInfo&, VkImage&, VmaAllocation&, bool);
bool create_buffer_cached(uint64_t, VkBufferUsageFlags, VkBuffer&, VmaAllocation&, void**, bool);
void destroy_image(VkImage, VmaAllocation);
void destroy_buffer(VkBuffer, VmaAllocation);
void invalidate_mapped(VmaAllocation, uint64_t);
int64_t prof_now();
void logf(const char*, ...);
}
""",
    "vk_menu.h": "#pragma once\n#include <algorithm>\nnamespace mkwvk { struct Options { int hdr_white = 200; }; extern Options opts; }\n",
    "vk_texture.h": "#pragma once\n#include \"vk_internal.h\"\nnamespace mkwvk { void full_barrier(VkCommandBuffer, const char*); }\n",
    "vk_work.h": "#pragma once\n",
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default="g++")
    parser.add_argument("--headers", required=True, type=Path)
    parser.add_argument("--width", type=int, default=640, help="the window's (3840: how long a 4K one takes)")
    args = parser.parse_args()
    w, h = args.width - 16, args.width * 9 // 16
    with tempfile.TemporaryDirectory(prefix="screenshot-vulkan-") as tmp:
        tmp = Path(tmp)
        for name, text in STANDINS.items():
            (tmp / name).write_text(text, encoding="utf-8")
        for name in ("vk_screenshot.h", "vk_screenshot.cpp", "png_encode.h", "vk_present_rect.h", "vk_paths.h"):
            (tmp / name).write_bytes((VK / name).read_bytes())
        if sys.platform == "win32":
            flags = [str(Path(os.environ.get("WINDIR", "C:/Windows")) / "System32/vulkan-1.dll")]
        else:   # (windows.h and what vk_screenshot.cpp calls of it: host/posix, as the Linux build has them)
            flags = ["-I" + str(ROOT / "host" / "posix"), "-lvulkan", "-pthread"]
            (tmp / "win32.cpp").write_text(
                "#include <windows.h>\n#include <sys/stat.h>\nextern \"C\" {\n"
                "DWORD GetFileAttributesA(LPCSTR p) { struct stat s; return stat(p, &s) ? INVALID_FILE_ATTRIBUTES : 0x80; }\n"
                "DWORD GetModuleFileNameA(HMODULE, LPSTR, DWORD) { return 0; }\n"
                "HANDLE GetCurrentThread(void) { return 0; }\n"
                "HRESULT SetThreadDescription(HANDLE, const wchar_t*) { return 0; }\n"
                "BOOL SetThreadPriority(HANDLE, int) { return 1; }\n}\n", encoding="utf-8")
        exe = tmp / "screenshot-vulkan.exe"
        units = [tmp / "vk_screenshot.cpp", ROOT / "tests" / "screenshot_vulkan.cpp"] + sorted(tmp.glob("win32.cpp"))
        subprocess.run([args.cxx, "-std=c++20", "-O2", "-I" + str(tmp), "-I" + str(args.headers), *map(str, units), *flags,
                        "-o", str(exe)], check=True)
        for name in ("direct", "scaled", "expanded", "native", "larger", "burst", "close"):
            (tmp / name).mkdir()
        subprocess.run([str(exe), str(tmp), str(args.width)], check=True, timeout=120)

        def files(name):
            return sorted(p.name for p in (tmp / name).iterdir())

        def rgb8(dx, dy):
            return bytes(v & 255 for y in range(h) for x in range(w) for v in (x + dx, y + dy, x + dx + y + dy))

        for name, dx, dy in (("direct", 5, 7), ("scaled", 0, 0), ("expanded", 0, 0), ("native", 0, 0)):
            both = name in ("expanded", "native")
            got = files(name)
            check(len(got) == 1 + both and got[-1].endswith(".png") and not any(".part" in f for f in got), "%s: %s" % (name, got))
            sdr = [f for f in got if not f.endswith(" HDR.png")]
            check(len(sdr) == 1, "%s: no picture for any program" % name)
            if args.width > 1000:
                continue   # (large ones are for the times: reading them here is slow)
            picture = read_png((tmp / name / sdr[0]).read_bytes())
            check(picture[:3] == (w, h, 8), "%s: %s" % (name, picture[:3]))
            if name != "native":
                check(picture[4] == rgb8(dx, dy), name + ": not the picture shown")
            if both:
                deep = read_png((tmp / name / (sdr[0][:-4] + " HDR.png")).read_bytes())
                check(deep[:3] == (w, h, 16), "%s: %s" % (name, deep[:3]))
                want = b"".join(struct.pack(">H", (v & 1023) << 6 | (v & 1023) >> 4) for y in range(h) for x in range(w) for v in (x, y, x + y))
                check(deep[4] == want, name + ": the HDR10 codes are not the picture's")
        check(files("larger") == [], "a window that grew: a file all the same")
        check(len(files("burst")) == 3, "three at once: %s" % files("burst"))
        got = files("close")
        check(len(got) == 1 and got[0].endswith(".png"), "the window closed while one was saved: %s" % got)
        if args.width <= 1000:
            check(read_png((tmp / "close" / got[0]).read_bytes())[4] == rgb8(5, 7), "close: not the picture shown")
    print("ok: screenshots on a Vulkan device")


if __name__ == "__main__":
    main()
