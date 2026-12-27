"""The player's screenshots (gpu/vk/vk_screenshot.cpp, gpu/vk/png_encode.h, the Screenshot key and row of vk_menu.cpp):

- png_encode.h compiled alone: its PNGs, read back here with zlib and the PNG filters, hold every pixel given, in 8 bits and in
  16 with the cICP chunk that says PQ and Rec. 2020; every chunk's CRC is right; a smooth picture is compressed;
- its HDR10 picture for an SDR screen: black, the paper white, brighter light and a plain colour as they should come out;
- the wiring: the copy is recorded before the overlays and never of a made frame, and collected before its fence is reset;
- the key: the row's keys are read, one press is one screenshot, an old press of another key and Alt or Ctrl do not count.

Run with: python -I tests/test_screenshot.py [--cxx clang++]
"""
import argparse
import re
import struct
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

RUN_ALL_ARGS = ["--cxx", "{cxx}"]

ROOT = Path(__file__).resolve().parents[1]
VK = ROOT / "gpu" / "vk"

ENCODER = r'''
#include "png_encode.h"
#include <cstdio>
#include <string>
using namespace mkwvk::png_encode;
static uint32_t noise(uint32_t v) { v *= 2654435761u; v ^= v >> 15; v *= 2246822519u; return v ^ v >> 13; }
static int sample(int kind, uint32_t x, uint32_t y, int c, int top) {
    if (kind == 0) return top / 3;                                      // flat
    if (kind == 1) return (int)((x * (c + 1) + y * 2) & top);           // smooth
    if (kind == 2) return (int)(noise(x + y * 4099 + c * 77) & top);    // noise
    return (x / 16 + y / 16) & 1 ? (int)((x + y) & top) : (int)(noise(x * y + c) & top & 7);   // blocks of both
}
int main(int argc, char** argv) {
    const std::string dir = argv[1];
    const uint32_t sizes[][2] = {{1, 1}, {333, 97}, {640, 360}};
    for (const auto& z : sizes)
        for (int kind = 0; kind < 4; kind++)
            for (int hdr = 0; hdr < 2; hdr++) {
                const uint32_t w = z[0], h = z[1];
                std::vector<uint8_t> plain;
                const auto out = encode(w, h, hdr != 0, [&](uint32_t y, uint8_t* to) {
                    uint8_t* const from = to;
                    for (uint32_t x = 0; x < w; x++)
                        for (int c = 0; c < 3; c++) {
                            const int v = sample(kind, x, y, c, hdr ? 1023 : 255);
                            if (hdr) *to++ = (uint8_t)(v >> 2), *to++ = (uint8_t)(v << 6);
                            else *to++ = (uint8_t)v;
                        }
                    plain.insert(plain.end(), from, to);
                });
                const std::string name = dir + "/" + std::to_string(w) + "_" + std::to_string(h) + "_" + std::to_string(kind) + "_" +
                                         std::to_string(hdr);
                FILE* f = std::fopen((name + ".png").c_str(), "wb");
                std::fwrite(out.data(), 1, out.size(), f), std::fclose(f);
                f = std::fopen((name + ".raw").c_str(), "wb");
                std::fwrite(plain.data(), 1, plain.size(), f), std::fclose(f);
            }
    // the PQ picture for an SDR screen, a line a pixel (203 nits: the paper white)
    const ToSdr sdr(203);
    const auto code = [](double nits) {
        const double l = std::pow(nits / 10000, 0.1593017578125);
        return (uint32_t)std::lround(1023 * std::pow((0.8359375 + 18.8515625 * l) / (1 + 18.6875 * l), 78.84375));
    };
    const double light[][3] = {{0, 0, 0}, {36.54, 36.54, 36.54}, {203, 203, 203}, {1000, 1000, 1000}, {10000, 10000, 10000}, {127.36, 14.03, 3.33}};
    for (const auto& p : light) {
        uint8_t rgb[3];
        sdr.pixel(code(p[0]) | code(p[1]) << 10 | code(p[2]) << 20, rgb);
        std::printf("%d %d %d\n", rgb[0], rgb[1], rgb[2]);
    }
}
'''

KEYS = r'''
#include <algorithm>
#include <cstdio>
constexpr int VK_F2 = 0x71, VK_F3 = 0x72, VK_F4 = 0x73, VK_F5 = 0x74, VK_F6 = 0x75, VK_F7 = 0x76, VK_F8 = 0x77, VK_F9 = 0x78,
              VK_F12 = 0x7B, VK_MENU = 0x12, VK_CONTROL = 0x11;
static bool down[256], queued[256];
static int GetAsyncKeyState(int k) { return down[k] ? 0x8000 : 0; }
static int take(int k) { const bool q = queued[k]; queued[k] = false; return q; }
struct Host { int (*take_key_press)(int); } windows{take}, linux_{nullptr};
static Host* host;
static struct { int screenshot_key = 1; } opts;
// @KEYS@
// @PRESSED@
#define CHECK(x) do { if (!(x)) { std::printf("FAIL: line %d: %s\n", __LINE__, #x); return 1; } } while (0)
int main() {
    CHECK(shot_keys[1] == VK_F12);
    for (Host* h : {&windows, &linux_}) {
        host = h;
        opts.screenshot_key = 1;
        const auto press = [](int k) { down[k] = queued[k] = true; };
        const auto release = [](int k) { down[k] = false; };
        CHECK(!screenshot_pressed(true));
        press(VK_F12);
        CHECK(screenshot_pressed(true));
        CHECK(!screenshot_pressed(true));   // (held)
        release(VK_F12);
        CHECK(!screenshot_pressed(true));
        press(VK_F9);                       // (another key of the row's, then the row set to it)
        CHECK(!screenshot_pressed(true));
        opts.screenshot_key = 2;
        CHECK(!screenshot_pressed(true));
        release(VK_F9);
        CHECK(!screenshot_pressed(true));
        press(VK_F9);
        CHECK(screenshot_pressed(true));
        release(VK_F9);
        for (int with : {VK_MENU, VK_CONTROL}) {
            down[with] = true, press(VK_F9);
            CHECK(!screenshot_pressed(true));
            down[with] = false, release(VK_F9);
            CHECK(!screenshot_pressed(true));
        }
        press(VK_F9);
        CHECK(!screenshot_pressed(false));  // (another window's)
        release(VK_F9);
        CHECK(!screenshot_pressed(true));
        opts.screenshot_key = 0;
        press(VK_F12);
        CHECK(!screenshot_pressed(true));   // (Off)
        release(VK_F12);
        screenshot_pressed(true);
    }
    return 0;
}
'''


def check(ok, why):
    if not ok:
        sys.exit("FAIL: " + why)


def function(source, marker):
    start = source.index(marker)
    end = source.index("{", start) + 1
    depth = 1
    while depth:
        depth += (source[end] == "{") - (source[end] == "}")
        end += 1
    return source[start:end]


def read_png(data):
    """(width, height, bit depth, the chunks but IDAT, the rows' bytes)"""
    check(data[:8] == b"\x89PNG\r\n\x1a\n", "no PNG signature")
    at, idat, chunks = 8, b"", {}
    while at < len(data):
        n, name = struct.unpack(">I4s", data[at:at + 8])
        body = data[at + 8:at + 8 + n]
        check(struct.unpack(">I", data[at + 8 + n:at + 12 + n])[0] == zlib.crc32(name + body), "%s: a wrong CRC" % name)
        if name == b"IDAT":
            idat += body
        else:
            chunks[name] = body
        at += 12 + n
    w, h, depth, colour = struct.unpack(">IIBB", chunks[b"IHDR"][:10])
    check(colour == 2, "not RGB")
    bpp = 3 * depth // 8
    raw, stride = zlib.decompress(idat), w * bpp
    check(len(raw) == (stride + 1) * h, "the wrong number of bytes")
    out, up = bytearray(), bytes(stride + bpp)
    for y in range(h):
        kind, line = raw[y * (stride + 1)], raw[y * (stride + 1) + 1:(y + 1) * (stride + 1)]
        row = bytearray(bpp)
        for i, v in enumerate(line):
            a, b, c = row[i], up[i + bpp], up[i]
            if kind == 1:
                v += a
            elif kind == 2:
                v += b
            elif kind == 4:
                p = a + b - c
                pa, pb, pc = abs(p - a), abs(p - b), abs(p - c)
                v += a if pa <= pb and pa <= pc else b if pb <= pc else c
            row.append(v & 255)
        out += row[bpp:]
        up = bytes(row)
    return w, h, depth, chunks, bytes(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default="clang++")
    args = parser.parse_args()
    menu = (VK / "vk_menu.cpp").read_text(encoding="utf-8")
    replay = (VK / "vk_replay.cpp").read_text(encoding="utf-8")

    with tempfile.TemporaryDirectory(prefix="screenshot-") as tmp:
        tmp = Path(tmp)
        keys = KEYS.replace("// @KEYS@", re.search(r"constexpr int shot_keys\[\] = .*?;\nconstexpr int kShotKeys = .*?;", menu, re.S).group(0))
        keys = keys.replace("// @PRESSED@", function(menu, "bool screenshot_pressed(bool mine) {"))
        for name, text in (("screenshot-encoder", ENCODER), ("screenshot-keys", keys)):
            (tmp / (name + ".cpp")).write_text(text, encoding="utf-8")
            subprocess.run([args.cxx, "-std=c++20", "-O2", "-Wall", "-Wextra", "-Wno-unused-parameter", "-I" + str(VK),
                            str(tmp / (name + ".cpp")), "-o", str(tmp / (name + ".exe"))], check=True)
        done = subprocess.run([str(tmp / "screenshot-keys.exe")], capture_output=True, text=True)
        check(done.returncode == 0, "the Screenshot key: " + done.stdout)
        colours = subprocess.run([str(tmp / "screenshot-encoder.exe"), str(tmp)], check=True, capture_output=True, text=True).stdout

        files = sorted(tmp.glob("*.png"))
        check(len(files) == 24, "24 pictures expected")
        for path in files:
            w, h, kind, hdr = map(int, path.stem.split("_"))
            data = path.read_bytes()
            got = read_png(data)
            check(got[:3] == (w, h, 16 if hdr else 8), path.name + ": its size or depth")
            check(got[4] == path.with_suffix(".raw").read_bytes(), path.name + ": its pixels are not those given")
            check(got[3].get(b"cICP") == (bytes((9, 16, 0, 1)) if hdr else None), path.name + ": its cICP chunk")
            if kind < 2 and w > 100:
                check(len(data) * 5 < len(got[4]), path.name + ": a flat or smooth picture not compressed")

    black, grey, white, bright, brightest, red = [tuple(map(int, line.split())) for line in colours.splitlines()]
    check(black == (0, 0, 0), "black is not black")
    check(all(abs(v - 118) <= 2 for v in grey), "18%% grey came out as %s, not 118" % (grey,))
    check(len(set(white)) == 1 and 230 <= white[0] < bright[0] < brightest[0] == 255, "white and brighter light are not in order")
    check(red[0] > 200 and red[1] < 12 and red[2] < 12, "sRGB's red came out as %s" % (red,))

    present = function(replay, "void present_image(")
    record = present.index("screenshot_record(f.cmd, f.done,")
    check("if (src && !present_kind.load()) screenshot_record(" in present, "a made frame could be the screenshot")
    check(present.index("const VkImage hdr_image") < record < present.index("menu_record(f.cmd"),
          "the screenshot is not copied between the window's picture and the overlays")
    check(present.index("vkWaitForFences(dev.device, 1, &f.done") < present.index("screenshot_collect(f.done);") <
          present.index("vkResetFences(dev.device, 1, &f.done)"), "a copy's fence is reset before it is collected")
    check("&r == &rows[kScreenshotRow]) screenshot_take(screenshots_folder)" in function(menu, "void menu_tick() {"),
          "Enter on Take a screenshot does not take one")
    check("constexpr int kScreenshotRow = kBugReportRow - 1;" in menu and
          re.search(r'\{TAB_GAMEPLAY, "Take a screenshot".*?\},\n[^{]*\{TAB_GAMEPLAY, "Bug report"', menu, re.S),
          "the row is not the one before the Bug report")
    print("ok: screenshots")


if __name__ == "__main__":
    main()
