"""A recording's host copy stays while a thread reads it ("corrupt recording at submit"; no game or GPU required).

The game may give a recording's control memory back while another thread submits or calls the recording. With a replay that
has caught up, the released copy was let go at the next walk, and the pool handed its block out again: between a
submission's check of its handle and its push, or between CallCommands' check and its copy into the caller. Compiles the
real functions of host/nvn_native.c against a replay stand-in and runs the release at those points.

python -I -B tests/test_nvn_copy_reader.py [--cc gcc]
"""
import argparse
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))   # (tests/srccut.py: python -I leaves this folder off the path)
from srccut import between, block   # noqa: E402

RUN_ALL_ARGS = ["--cc", "gcc"]

ROOT = Path(__file__).resolve().parents[1]

HEAD = r"""
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define LONG long
#define LONG64 long long
#define InterlockedAdd64(p, v) __atomic_add_fetch(p, v, __ATOMIC_SEQ_CST)
#define InterlockedIncrement(p) __atomic_add_fetch(p, 1, __ATOMIC_SEQ_CST)
/* (the locks: one thread plays every part, so a lock only has to be free when it is taken) */
typedef struct { int shared, exclusive; } SRWLOCK;
#define SRWLOCK_INIT {0, 0}
static int bad;
#define CHECK(what, ok) do { if (!(ok)) printf("FAIL: %s\n", what), bad++; } while (0)
static void AcquireSRWLockShared(SRWLOCK *l) { CHECK("shared lock while exclusive", !l->exclusive); l->shared++; }
static void ReleaseSRWLockShared(SRWLOCK *l) { l->shared--; }
static void AcquireSRWLockExclusive(SRWLOCK *l) { CHECK("exclusive lock while taken", !l->exclusive && !l->shared); l->exclusive = 1; }
static void ReleaseSRWLockExclusive(SRWLOCK *l) { l->exclusive = 0; }
typedef int CRITICAL_SECTION;
static void EnterCriticalSection(CRITICAL_SECTION *c) { (*c)++; }
static void LeaveCriticalSection(CRITICAL_SECTION *c) { (*c)--; }
static void die(const char *f, ...) { va_list a; va_start(a, f); vprintf(f, a); va_end(a); puts(""); exit(3); }
static void hos_log(const char *f, ...) { (void)f; }
static uint64_t pushed, replayed;
static uint64_t rx_nvn_pushed(void) { return pushed; }
static uint64_t rx_nvn_replayed(void) { return replayed; }
/* (the pool: a block put back is written over at once, as its next owner would) */
static int let_go;
static void pool_put(void *b, unsigned cls) { memset(b, 0xee, 64), let_go++; (void)cls; }
typedef struct { int n; uint64_t h[64]; } held_submit;
static held_submit held[4];
static volatile LONG nheld;
static CRITICAL_SECTION held_cs;
static int hold_on;
static void held_init(void) {}
static uint64_t held_count(void) { return (uint64_t)nheld; }
typedef struct { uint64_t cmd_used, hw_used, last_rec; } nvn_cmd;
typedef struct { uint8_t *seg, *cur, *end; } cmd_rec;
static uint8_t seg[4096];
static cmd_rec the_rec = {seg, seg, seg + sizeof seg};
static cmd_rec *cmd_host(nvn_cmd *o) { (void)o; return &the_rec; }
"""

MID = r"""
static uint64_t in_call_release;
static void cmd_reserve_rec(cmd_rec *r, size_t need) {
    (void)r, (void)need;
    if (in_call_release) CHECK("CallCommands holds the copies' lock from its check to its copy", copy_lock.shared == 1);
}
static void release_at_ctl(uint64_t ctl) {   /* another thread's AddControlMemory, then a second walk */
    release_copies(ctl, ctl + 64);
    release_copies(0x900000, 0x900040);
}
static uint64_t release_in_resolve, release_in_push;
static void resolve_deferred(uint8_t *p) {
    if (release_in_resolve) {
        const int before = let_go;
        release_at_ctl(release_in_resolve);
        CHECK("a submission's copy is kept from its check to its push", let_go == before && p[8] == 0x5a);
        release_in_resolve = 0;
    }
}
static int hos_vcore_away(void) { return 0; }
static void hos_vcore_back(void) {}
void hos_renderer_wait(void) {}
static void rx_nvn_submit(const uint64_t *h, int n) { (void)h, (void)n; pushed++; }
static void rx_nvn_submit_q(const uint64_t *h, int n, uint64_t q) {
    (void)q, (void)n;
    pushed++;
    if (release_in_push) {   /* (released after the push, before the submission leaves) */
        const int before = let_go;
        release_at_ctl(release_in_push);
        CHECK("a copy released inside the push is kept", let_go == before && ((uint8_t *)(uintptr_t)h[0])[8] == 0x5a);
        release_in_push = 0;
    }
}
typedef struct { uint64_t submits; } nvn_queue;
typedef struct { uint64_t x[31]; } Ctx;
#define P(i) ((void *)(uintptr_t)c->x[i])
#define I(i) ((int)c->x[i])
#define PN(i, n) ((void)(n), P(i))
#define NV(name) static void name(Ctx *c)
"""

MAIN = r"""
static uint64_t make(uint64_t ctl) {   /* EndRecording's part: a live copy tied to ctl */
    copy_prefix *pre = calloc(1, 256);
    pre->magic = COPY_MAGIC, pre->bytes = sizeof *pre + 48;
    uint8_t *copy = (uint8_t *)(pre + 1);
    memset(copy, 0x5a, 48);
    if (!rec_buckets) rec_buckets = calloc(REC_BUCKETS, sizeof *rec_buckets);
    rec_node *n = calloc(1, sizeof *n);
    n->ctl = ctl, n->copy = copy;
    const unsigned b = rec_bucket(ctl);
    n->next = rec_buckets[b], rec_buckets[b] = n, ncopies++;
    live_handle_add((uint64_t)(uintptr_t)copy);
    return (uint64_t)(uintptr_t)copy;
}
static void submit(uint64_t *h, int n) {
    nvn_queue q = {0};
    Ctx c = {{(uint64_t)(uintptr_t)&q, (uint64_t)n, (uint64_t)(uintptr_t)h}};
    nvnQueueSubmitCommands(&c);
}
int main(void) {
    /* released with nothing in between: let go once the replay is past the earlier submissions, as before */
    pushed = 5, replayed = 4;
    make(0x10000);
    release_at_ctl(0x10000);
    CHECK("waits for the submissions made before the release", let_go == 0);
    replayed = 5;
    release_copies(0x900000, 0x900040);
    CHECK("then let go", let_go == 1 && ndead == 0);

    /* released between a submission's check and its push, the replay caught up */
    for (int at_push = 0; at_push < 2; at_push++) {
        const int before = let_go;
        uint64_t h = make(0x20000);
        *(at_push ? &release_in_push : &release_in_resolve) = 0x20000;
        submit(&h, 1);
        CHECK("the release ran", !release_in_resolve && !release_in_push && ndead == 1);
        release_copies(0x900000, 0x900040);
        CHECK("kept until the replay passes that submission", let_go == before && ((uint8_t *)(uintptr_t)h)[8] == 0x5a);
        replayed = pushed;
        release_copies(0x900000, 0x900040);
        CHECK("let go after it", let_go == before + 1 && ndead == 0);
        CHECK("no submission is counted any more", copy_submitters == 0);
    }

    /* the same with submissions held until a flush (HOS_NVN_HOLD=1) */
    {
        const int before = let_go;
        uint64_t h = make(0x30000);
        hold_on = 1, release_in_resolve = 0x30000;
        submit(&h, 1);
        release_copies(0x900000, 0x900040);
        CHECK("held: kept", let_go == before && nheld == 1 && copy_submitters == 0);
        rx_nvn_submit(held[0].h, held[0].n), nheld = 0;
        release_copies(0x900000, 0x900040);
        CHECK("held: kept until the replay passes the flush", let_go == before);
        replayed = pushed;
        release_copies(0x900000, 0x900040);
        CHECK("held: let go after it", let_go == before + 1);
        hold_on = 0;
    }

    /* CallCommands: the check, the size and the copy under one hold of the lock */
    nvn_cmd o = {0};
    const uint64_t h = make(0x40000);
    in_call_release = 1;
    inline_recording(&o, h);
    CHECK("called recording copied", the_rec.cur == seg + 32 && seg[0] == 0x5a && seg[31] == 0x5a);
    CHECK("the lock is given back", !copy_lock.shared && !copy_lock.exclusive);
    copy_prefix *pre = (copy_prefix *)(uintptr_t)h - 1;
    pre->bytes = sizeof *pre + 16;   /* (an empty recording) */
    inline_recording(&o, h);
    CHECK("empty: nothing copied, the lock given back", the_rec.cur == seg + 32 && !copy_lock.shared);

    /* many released at once: the list grows */
    for (int i = 0; i < 1500; i++) make(0x100000 + 64u * (unsigned)i);
    const int before = let_go;
    pushed++;
    release_copies(0x100000, 0x100000 + 64 * 1500);
    CHECK("all wait", ndead == 1500 && let_go == before);
    replayed = pushed;
    release_copies(0x900000, 0x900040);
    CHECK("all let go", ndead == 0 && let_go == before + 1500);
    if (bad) return 1;
    puts("nvn copy readers: ok");
    return 0;
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default="gcc")
    args = parser.parse_args()
    nvn = (ROOT / "host/nvn_native.c").read_text(encoding="utf-8")
    # (from the copies' table to the control memory's release, whole; the sweep and EndRecording need the guest's memory)
    decls = between(nvn, "typedef struct rec_node {", "/* Copies whose control memory the game reused")
    check = between(nvn, "static void check_handle_locked(", "/* a called recording is copied into the caller at the call")
    source = "\n".join([HEAD, decls, MID, check, block(nvn, "static void inline_recording("),
                        block(nvn, "NV(nvnQueueSubmitCommands)"), MAIN])
    with tempfile.TemporaryDirectory(prefix="nvn-copy-reader-") as tmp:
        src = Path(tmp) / "t.c"
        exe = Path(tmp) / "t.exe"
        src.write_text(source, encoding="utf-8")
        subprocess.run([args.cc, "-std=gnu11", "-Wall", "-Wextra", "-Werror", "-Wno-unused-function", "-Wno-unused-variable", str(src), "-o", str(exe)], check=True)
        subprocess.run([str(exe)], check=True, timeout=60)


if __name__ == "__main__":
    main()
