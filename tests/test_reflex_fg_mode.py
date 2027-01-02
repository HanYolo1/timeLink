"""NVIDIA Reflex's sleep mode with frame generation (gpu/vk/vk_reflex.cpp wanted_mode, compiled with stand-ins): while frame
generation runs Reflex is at least On, the row's Off included; without it the row decides; RX_VK_REFLEX is over both.

python -I -B tests/test_reflex_fg_mode.py [--cxx clang++]
"""
import argparse
import os
from pathlib import Path
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))   # (python -I leaves the check's own folder off the path)
from srccut import block  # noqa: E402

RUN_ALL_ARGS = ["--cxx", "{cxx}"]
ROOT = Path(__file__).resolve().parents[1]

PREFIX = r'''
#include <algorithm>
#include <cstdio>
#include <cstdlib>
struct { int reflex = 0; } opts;
bool fg = false;
bool framegen_on() { return fg; }
'''

MAIN = r'''
int main(int argc, char** argv) {
    const int env = argc > 1 ? atoi(argv[1]) : -1;   // (RX_VK_REFLEX as this run has it; -1: unset)
    int bad = 0;
    for (int row = 0; row <= 2; row++)
        for (const bool running : {false, true}) {
            opts.reflex = row, fg = running;
            const int want = env >= 0 ? env : running && row == 0 ? 1 : row;
            if (wanted_mode() != want)
                bad = 1, std::printf("FAIL: RX_VK_REFLEX %d, row %d, frame generation %s: mode %d, wanted %d\n", env, row,
                                     running ? "on" : "off", wanted_mode(), want);
        }
    return bad;
}
'''


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cxx", default="g++")
    p.add_argument("--source", type=Path, default=ROOT)
    a = p.parse_args()
    reflex = (a.source / "gpu/vk/vk_reflex.cpp").read_text(encoding="utf-8")
    with tempfile.TemporaryDirectory(prefix="reflex-fg-mode-") as temp:
        cpp, exe = Path(temp) / "fixture.cpp", Path(temp) / "fixture.exe"
        cpp.write_text(PREFIX + block(reflex, "int wanted_mode() {") + MAIN, encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-Wall", "-Wextra", "-Werror", str(cpp), "-o", str(exe)], check=True)
        base = {k: v for k, v in os.environ.items() if k != "RX_VK_REFLEX"}
        for value in (None, "0", "2"):
            subprocess.run([str(exe)] + ([value] if value else []), check=True,
                           env={**base, **({"RX_VK_REFLEX": value} if value else {})})
    print("PASS: Reflex at least On while frame generation runs, the row's own mode without it, RX_VK_REFLEX over both")


if __name__ == "__main__":
    main()
