"""The recording of the game's busiest lifted functions (host/hot_record.c) and the list a build makes of it (nx2/hot_list.py):
the real recorder over threads that run authored "lifted" functions for known shares of their time, its file, and the list. No game.

    python -I -B tests/test_hot_record.py [--cc clang] [--run wine]     (--cc x86_64-w64-mingw32-clang --run wine
                                                                     --ms 12000: the Windows recorder)
"""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "nx2"), str(ROOT / "third_party/a64-kit/tools")]
import hot_list  # noqa: E402
import oot_patches  # noqa: E402

PROGRAM = r'''
#include "hos.h"
#include <windows.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
int64_t hos_now_ns(void) {
    static LARGE_INTEGER f;
    LARGE_INTEGER c;
    if (!f.QuadPart) QueryPerformanceFrequency(&f);
    QueryPerformanceCounter(&c);
    return (int64_t)((double)c.QuadPart * 1e9 / (double)f.QuadPart);
}
void hos_log(const char *fmt, ...) { va_list a; va_start(a, fmt); vprintf(fmt, a); va_end(a); printf("\n"); fflush(stdout); }
static volatile uint64_t sink;
#define SPIN(ms) do { const int64_t until_ = hos_now_ns() + (ms) * 1000000ll; while (hos_now_ns() < until_) for (int i_ = 0; i_ < 20000; i_++) sink += i_; } while (0)
/* (a helper of the host's the lifted code calls, with a stack frame of its own: charged to its caller) */
__attribute__((noinline)) void helper(int ms) { volatile char big[600]; big[0] = 1; SPIN(ms); big[1] = big[0]; }
__attribute__((noinline)) void f_80001000(Ctx *c) { (void)c; SPIN(6); }
__attribute__((noinline)) void f_80002000(Ctx *c) { (void)c; helper(3); sink++; }
__attribute__((noinline)) void f_80003000(Ctx *c) { f_80001000(c); f_80002000(c); sink++; }
__attribute__((noinline)) void f_80004000(Ctx *c) { (void)c; Sleep(1); sink++; }
const uint32_t a64_fn_count = 4;
const uint32_t a64_fn_addr[] = {0x80001000, 0x80002000, 0x80003000, 0x80004000};
const A64Fn a64_fn_ptr[] = {(A64Fn)f_80001000, (A64Fn)f_80002000, (A64Fn)f_80003000, (A64Fn)f_80004000};
static HANDLE th[3];
int hos_thread_handles(HANDLE *out, char (*names)[64], int max) {
    for (int i = 0; i < 3 && i < max; i++) out[i] = th[i], strcpy(names[i], "t");
    return 3;
}
static volatile LONG rounds;
static DWORD WINAPI busy(void *p) { (void)p; for (;;) { f_80003000(NULL); InterlockedIncrement(&rounds); } return 0; }
static DWORD WINAPI idle(void *p) { (void)p; for (;;) f_80004000(NULL); return 0; }
void hos_hot_record_start(void);
int main(int argc, char **argv) {
    th[0] = CreateThread(NULL, 0, busy, NULL, 0, NULL);
    th[1] = CreateThread(NULL, 0, idle, NULL, 0, NULL);
    th[2] = CreateThread(NULL, 0, busy, NULL, 0, NULL);
    hos_hot_record_start();
    Sleep(argc > 1 ? atoi(argv[1]) : 2500);
    printf("rounds %ld\n", (long)rounds);
    fflush(stdout);
    _exit(0);
}
'''


def record(cc, run, folder, ms):
    windows = "mingw" in Path(cc).name
    (folder / "main.c").write_text(PROGRAM)
    for h in ("a64_suyu.h", "a64_fpx.h"):   # (the lift's, which nothing here uses)
        (folder / h).write_text("")
    exe = folder / ("hot.exe" if windows else "hot")
    posix = ROOT / "host/posix"
    base = [cc, "-O2", "-g0", "-mcx16", "-Wno-everything" if "clang" in Path(cc).name else "-w", "-Werror=implicit-function-declaration", "-I" + str(folder), "-I" + str(ROOT / "host"),
            "-I" + str(ROOT / "third_party/a64-kit/rt"), "-DHOT_SAVE_SECONDS=1"]
    if not windows:
        base += ["-I" + str(posix), "-D_GNU_SOURCE", "-funwind-tables"]
    libs = [] if windows else [str(posix / "prof.c"), str(posix / "win32_posix.c"), "-lpthread", "-ldl", "-lm"]
    made = subprocess.run(base + [str(folder / "main.c"), str(ROOT / "host/hot_record.c")] + libs + ["-o", str(exe)],
                          capture_output=True, text=True)
    assert made.returncode == 0, made.stderr[-4000:]
    out = folder / "hot code é.txt"
    env = {k: v for k, v in os.environ.items() if k != "HOS_HOT_RECORD"}

    def play(ms=ms, **more):
        r = subprocess.run(run + [str(exe), str(ms)], env=dict(env, **more), cwd=folder, capture_output=True, text=True, timeout=60)
        assert r.returncode == 0, (r.returncode, r.stdout, r.stderr[-2000:])
        return r.stdout
    assert "hot code" not in play(200) and not out.exists(), "nothing is recorded unless it is asked for"
    path = str(out) if not windows else "hot code.txt"
    out = out if not windows else folder / "hot code.txt"
    said = play(HOS_HOT_RECORD=path)
    print(said.strip())
    counts, seconds = hot_list.read_recording(out)
    for _ in range(8):   # (a busy PC stops a thread slowly, so the recorder looks seldom: more sessions, which add up)
        if sum(counts.values()) >= 100:
            break
        play(HOS_HOT_RECORD=path)
        counts, seconds = hot_list.read_recording(out)
    total = sum(counts.values())
    assert total >= 40, counts
    assert set(counts) <= {"f_80001000", "f_80002000", "f_80003000", "f_80004000"}
    # (6 ms in the first function, 3 ms in a helper the second one calls; the third only calls them, and the fourth sleeps)
    assert 0.4 < counts["f_80001000"] / total < 0.9 and 0.1 < counts["f_80002000"] / total < 0.6, counts
    assert counts["f_80004000"] <= 0.1 * total, counts
    assert re.search(r"stopped for [\d.]+ us a look", said), said
    play(HOS_HOT_RECORD=path)   # (a second session adds to the first)
    again, more = hot_list.read_recording(out)
    assert sum(again.values()) > total and more > seconds, (again, more)
    # (an hour is enough: nothing more is recorded, and the file stays)
    text = re.sub(r"seconds \d+", "seconds 3600", out.read_text())
    out.write_text(text)
    assert "enough" in play(1500, HOS_HOT_RECORD=path) and out.read_text() == text
    # (the game built with a recording does not record)
    made = subprocess.run(base + ["-DTIMELINK_HOT_CODE", "-c", str(ROOT / "host/hot_record.c"), "-o", str(folder / "off.o")],
                          capture_output=True, text=True)
    assert made.returncode == 0, made.stderr


def lists(folder):
    cold = hot_list.stay_cold()
    assert cold == {"f_80706be0", "f_83b6ea90", "f_8263e8e0"}, cold
    # (a new patch that replaces a float helper's call must be in stay_cold: the lift names those calls otherwise in a hot function)
    source = (ROOT / "nx2/oot_patches.py").read_text(encoding="utf-8")
    code = re.sub(r"^\s*#.*$", "", source, flags=re.M)
    named = {re.findall(r"^(?:def )?(\w+)", code[:m.start()], re.M)[-1] for m in re.finditer(r"a64_fpx_", code)}
    assert named == {"STEP_OLD", "STEP_HOOK", "patch_frame_seconds", "TURN_RATE_OLD", "TURN_RATE_NEW"}, named
    assert oot_patches.STEP_SITES and oot_patches.TURN_RATE_HEAD

    counts = {"f_80706be0": 900000, "f_80000010": 50000, "f_80000020": 30000, "f_80000030": 20000, "f_80000040": 1}
    names, held = hot_list.choose({k: v for k, v in counts.items() if k not in cold})
    assert names[:3] == ["f_80000010", "f_80000020", "f_80000030"] and "f_80000040" not in names and held > 0.99
    assert names[3:] == hot_list.ZSTD_DECODER
    assert "f_80706be0" not in hot_list.choose(counts)[0]

    work = folder / "work"
    work.mkdir()
    hot, rec, said = work / "hot_funcs.txt", folder / "rec.txt", []

    def use(path):
        said.clear()
        return hot_list.use_recording(path and str(path), str(work), said.append)

    def write(samples):
        rec.write_text("%s\nseconds 1200\nf_80000010 %d\nnot a line\nf_80000020 %d\n" % (hot_list.HEAD, samples, samples // 2))
    assert not use(None) and not hot.exists() and not said
    write(100)
    assert not use(rec) and not hot.exists() and "too short" in said[0]
    write(40000)
    assert use(rec) and "20 minutes" in said[0]
    lines = hot.read_text().split("\n")
    assert lines[0] == hot_list.MARK and lines[1:3] == ["f_80000010", "f_80000020"]
    stamp = hot.stat().st_mtime_ns
    assert use(rec) and hot.stat().st_mtime_ns == stamp, "the same recording leaves the list as it is"
    assert not use(None) and not hot.exists(), "no recording: the list made from one goes"
    rec.write_text("something else\n")
    assert not use(rec) and "could not be read" in said[0]
    assert not use(folder / "none.txt") and "could not be read" in said[0]
    hot.write_text("f_80000099\n")
    write(40000)
    assert not use(rec) and hot.read_text() == "f_80000099\n", "a developer's own list stays"


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--cc", default=shutil.which("clang") or shutil.which("gcc") or shutil.which("cc"))
    p.add_argument("--run", default="")
    p.add_argument("--ms", type=int, default=2500, help="how long it records (Wine stops a thread slowly: 12000)")
    a = p.parse_args()
    with tempfile.TemporaryDirectory(prefix="timeLink-hot-") as d:
        lists(Path(d))
        if a.cc and (sys.platform != "win32" or "mingw" in a.cc):
            record(a.cc, a.run.split(), Path(d), a.ms)
            print("ok: the recorder and the list")
        else:
            print("ok: the list (no compiler here for the recorder)")


if __name__ == "__main__":
    main()
