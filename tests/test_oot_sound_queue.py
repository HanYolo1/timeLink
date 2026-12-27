"""The game's queue of sounds to stop is added to under the queue's own lock (host/oot_sound_queue.c, nx2/oot_patches.py's
patch_sound_queue, host/nn_os_sync.c's hos_guest_mutex_lock): the crash entering adult Lost Woods.

The lift's text (a function shaped as the lift writes it, with two returns and a tail call) goes through patch_sound_queue: the
adder is wrapped once, a second run changes nothing, other text is left alone, the supported build only.

That patched text, host/oot_sound_queue.c as it is and the mutex code cut from host/nn_os_sync.c are then built over pthreads:
- the adder runs with the module's mutex (+0x30) held by its own thread and leaves it free, whichever way it returns;
- while another thread holds the mutex through the game's LockMutex, the adder waits until it is unlocked, and the log says so;
  while the adder holds it, LockMutex waits;
- called with the mutex already its own, it does not block, and the mutex is still held after;
- the log speaks at the 1st, 10th and 100th wait only, never for an add that did not wait;
- a null module, and HOS_SOUND_QUEUE_LOCK=0 (said once): the game's adder alone, no lock.
Two broken host locks must fail: one that does not wait for the owner, and one that says it did not wait.

python -I -B tests/test_oot_sound_queue.py [--cc gcc]
"""
import argparse
import inspect
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "nx2"), str(ROOT / "tests")]
import oot_patches  # noqa: E402
from srccut import block  # noqa: E402

LIFTED = '''#include "a64.h"
void f_80000100(Ctx *__restrict A64_NOESC c) {
    c->x[7] += 1;
return;
}
void f_833316a0(Ctx *__restrict A64_NOESC c) {
    c->x[30] = 0x833316e8ULL;
    in_adder(c);
if (c->x[1] == 1) { goto L_833316f0; }
if (c->x[1] == 2) { TAILCALL(f_80000100); }
    c->x[0] = 0x5ULL;
return;
L_833316f0:;
    c->x[0] = 0x6ULL;
return;
}
void f_833317d0(Ctx *__restrict A64_NOESC c) {
c->x[30] = 0x833317e0ULL; f_833316a0(c);
}
'''

A64_H = '''#pragma once
#include <stdint.h>
#define A64_NOESC
typedef struct { uint64_t x[31]; } Ctx;
typedef void (*A64Fn)(Ctx *);
#define TAILCALL(f) do { f(c); return; } while (0)
void in_adder(Ctx *c);
void f_833316a0(Ctx *c);
void f_833317d0(Ctx *c);
'''

HOS_H = '''#pragma once
#include "a64.h"
int64_t hos_now_ns(void);
void hos_log(const char *fmt, ...);
int hos_guest_mutex_lock(uint64_t guest, uint64_t lr);
void hos_guest_mutex_unlock(uint64_t guest, uint64_t lr);
'''

LOCK_HLE = "HLE(_ZN2nn2os9LockMutexEPNS0_9MutexTypeE) {"
UNLOCK_HLE = "HLE(_ZN2nn2os11UnlockMutexEPNS0_9MutexTypeE) {"
CUT = ["static int mutex_take(Obj *m, HosThread *self) {", "static void mutex_give(Obj *m) {",
       "static void mutex_lock(Obj *m, uint64_t guest, uint64_t lr) {", "static int mutex_unlock(Obj *m) {",
       "static void host_watch(const char *what, uint64_t guest, uint64_t lr, Obj *m) {",
       "int hos_guest_mutex_lock(uint64_t guest, uint64_t lr) {", "void hos_guest_mutex_unlock(uint64_t guest, uint64_t lr) {",
       LOCK_HLE, UNLOCK_HLE]

FIXTURE = r'''#define _GNU_SOURCE
#include "hos.h"
#include <pthread.h>
#include <stdarg.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#define CHECK(x) do { if (!(x)) { fprintf(stderr, "FAIL:%d %s\n", __LINE__, #x); exit(1); } } while (0)
/* (the Win32 calls the mutex uses, on pthreads) */
typedef pthread_mutex_t SRWLOCK;
typedef pthread_cond_t CONDITION_VARIABLE;
typedef int LONG;
static void AcquireSRWLockExclusive(SRWLOCK *l) { pthread_mutex_lock(l); }
static void ReleaseSRWLockExclusive(SRWLOCK *l) { pthread_mutex_unlock(l); }
static void WakeConditionVariable(CONDITION_VARIABLE *cv) { pthread_cond_signal(cv); }
static void WakeAllConditionVariable(CONDITION_VARIABLE *cv) { pthread_cond_broadcast(cv); }
static LONG InterlockedIncrement(volatile LONG *v) { return __atomic_add_fetch(v, 1, __ATOMIC_SEQ_CST); }
int64_t hos_now_ns(void) {
    struct timespec t;
    clock_gettime(CLOCK_MONOTONIC, &t);
    return (int64_t)t.tv_sec * 1000000000 + t.tv_nsec;
}
static int hos_cv_sleep(void *cv, void *lk, unsigned ms) {
    struct timespec t;
    clock_gettime(CLOCK_REALTIME, &t);
    t.tv_sec += ms / 1000;
    return pthread_cond_timedwait((pthread_cond_t *)cv, (pthread_mutex_t *)lk, &t) == 0;
}
static int logs;
static char last_log[512];
void hos_log(const char *fmt, ...) {
    va_list a;
    va_start(a, fmt);
    vsnprintf(last_log, sizeof last_log, fmt, a);
    va_end(a);
    __atomic_add_fetch(&logs, 1, __ATOMIC_SEQ_CST);
}
typedef struct { int id; } HosThread;
static _Thread_local HosThread me;
static HosThread *hos_self(void) { return &me; }
static const char *hos_thread_name(HosThread *t) { (void)t; return "a thread"; }
typedef struct Obj {
    uint64_t key;
    SRWLOCK lk;
    CONDITION_VARIABLE cv;
    HosThread *owner;
    int count, mwait, reserved;
} Obj;
enum { K_MUTEX = 1 };
enum { MODULE = 0x5000, MUTEX = MODULE + 0x30 };
static Obj mo = {.key = MUTEX, .lk = PTHREAD_MUTEX_INITIALIZER, .cv = PTHREAD_COND_INITIALIZER};
static Obj *obj(uint64_t key, int kind) { CHECK(key == MUTEX && kind == K_MUTEX); return &mo; }
static int watched(uint64_t m) { (void)m; return 0; }
static void watch_log(const char *w, uint64_t m, uint64_t cv, Ctx *c, Obj *o) { (void)w, (void)m, (void)cv, (void)c, (void)o; }
static void spin_until_free(Obj *o) { (void)o; }
static volatile int hos_chain_on;
enum { HOS_CHAIN_WAIT = 1, HOS_CHAIN_WOKE, HOS_CHAIN_SIGNAL };
static void hos_chain_note(int kind, uint64_t key, uint64_t lr) { (void)kind, (void)key, (void)lr; }
#define HOS_CHAIN(kind, key) ((void)(kind), (void)(key))
#define ARG(i) (c->x[i])
#define HLE(name) static void name(Ctx *c)
@CUT@

static void lock_m(void) { Ctx c = {{MUTEX}}; _ZN2nn2os9LockMutexEPNS0_9MutexTypeE(&c); }
static void unlock_m(void) { Ctx c = {{MUTEX}}; _ZN2nn2os11UnlockMutexEPNS0_9MutexTypeE(&c); }
static HosThread *owner(void) { return __atomic_load_n(&mo.owner, __ATOMIC_SEQ_CST); }
static int sleepers(int n) {   /* n threads asleep on the mutex, within 5 s */
    for (int i = 0; i < 5000; i++) {
        if (__atomic_load_n(&mo.mwait, __ATOMIC_SEQ_CST) == n) return 1;
        nanosleep(&(struct timespec){0, 1000000}, NULL);
    }
    return 0;
}

static int locked = 1, adds, hold, want_count = 1;   /* (locked: the adder must find the mutex its own) */
static int update_in;
void in_adder(Ctx *c) {
    (void)c;
    if (locked) CHECK(owner() == hos_self() && mo.count == want_count);
    __atomic_add_fetch(&adds, 1, __ATOMIC_SEQ_CST);
    if (hold) { CHECK(sleepers(1)); CHECK(!__atomic_load_n(&update_in, __ATOMIC_SEQ_CST)); }
}
static uint64_t add(uint64_t module, uint64_t way) {
    Ctx c = {{module, way}};
    f_833317d0(&c);
    return way == 2 ? c.x[7] : c.x[0];
}
static void *adder(void *p) { (void)p; CHECK(add(MODULE, 0) == 5); return NULL; }
static void *update(void *p) {
    (void)p;
    CHECK(sleepers(0));
    while (!__atomic_load_n(&adds, __ATOMIC_SEQ_CST)) nanosleep(&(struct timespec){0, 100000}, NULL);
    lock_m();
    __atomic_store_n(&update_in, 1, __ATOMIC_SEQ_CST);
    unlock_m();
    return NULL;
}
static void contended(void) {   /* (the game's update holds the mutex; an add on another thread waits for its unlock) */
    pthread_t t;
    lock_m();
    adds = 0;
    CHECK(pthread_create(&t, NULL, adder, NULL) == 0);
    CHECK(sleepers(1));
    CHECK(!__atomic_load_n(&adds, __ATOMIC_SEQ_CST));
    unlock_m();
    pthread_join(t, NULL);
    CHECK(adds == 1 && !owner());
}

int main(int argc, char **argv) {
    if (argc > 1 && !strcmp(argv[1], "off")) {
        locked = 0;
        lock_m();   /* (held: an adder that took the lock would count 2) */
        pthread_t t;
        CHECK(pthread_create(&t, NULL, adder, NULL) == 0);
        pthread_join(t, NULL);
        CHECK(adds == 1 && add(MODULE, 1) == 6 && adds == 2 && mo.count == 1);
        unlock_m();
        CHECK(logs == 1 && strstr(last_log, "HOS_SOUND_QUEUE_LOCK=0"));
        puts("PASS: HOS_SOUND_QUEUE_LOCK=0: the game's adder alone, said once");
        return 0;
    }
    CHECK(add(MODULE, 0) == 5 && !owner());
    CHECK(add(MODULE, 1) == 6 && !owner());
    CHECK(add(MODULE, 2) == 1 && !owner());
    CHECK(adds == 3 && logs == 0);
    locked = 0;
    CHECK(add(0, 0) == 5 && adds == 4 && !owner());
    locked = 1;
    lock_m();   /* (reached from the update, on its own thread) */
    want_count = 2;
    CHECK(add(MODULE, 0) == 5 && owner() == hos_self() && mo.count == 1);
    want_count = 1;
    unlock_m();
    CHECK(!owner() && logs == 0);
    puts("PASS: the adder runs with the queue's mutex held and leaves it as it was, whichever way it returns");

    contended();
    CHECK(logs == 1 && strstr(last_log, " 1 times in 5 adds"));
    for (int i = 2; i <= 100; i++) {
        contended();
        CHECK(logs == (i < 10 ? 1 : i < 100 ? 2 : 3));
    }
    CHECK(strstr(last_log, " 100 times in 104 adds"));
    pthread_t t;
    adds = 0, hold = 1;
    CHECK(pthread_create(&t, NULL, update, NULL) == 0);
    CHECK(add(MODULE, 0) == 5);
    pthread_join(t, NULL);
    CHECK(update_in && !owner() && logs == 3);
    puts("PASS: the adder and the queue's update wait for each other; the 1st, 10th and 100th wait logged");
    return 0;
}
'''


def text_checks():
    out, found = oot_patches.patch_sound_queue(LIFTED)
    assert found == 1
    assert out.count(oot_patches.SOUND_QUEUE_HEAD) == 1 and out.count(oot_patches.SOUND_QUEUE_DECL) == 1
    assert out.count("hos_oot_sound_queue_add(c, game_833316a0)") == 1
    back = out.replace(oot_patches.SOUND_QUEUE_NEW, oot_patches.SOUND_QUEUE_HEAD).replace(oot_patches.SOUND_QUEUE_DECL, "")
    assert back == LIFTED, "something else in the text was changed"
    assert oot_patches.patch_sound_queue(out) == (out, 1), "a second run changed the text"
    other = LIFTED.replace("f_833316a0", "f_833316b0")
    assert oot_patches.patch_sound_queue(other) == (other, 0), "another function was changed"
    assert "patch_sound_queue(out) if protect_hearts else" in inspect.getsource(oot_patches.patch_file), \
        "the edit is made on builds other than the supported one"
    whole, counts, _ = oot_patches.patch_file(LIFTED, "code_000.c", True)
    assert whole == out and counts["sound stop queue"] == 1
    assert oot_patches.patch_file(LIFTED, "code_000.c", False)[0] == LIFTED
    print("PASS: nx2/oot_patches.py: the adder wrapped once, a second run changes nothing, other text and other builds left alone")
    return out


def build(cc, tmp, name, mutex, lifted):
    d = tmp / name
    (d / "host").mkdir(parents=True)
    (d / "gpu" / "vk" / "compat").mkdir(parents=True)
    env = "gpu/vk/compat/timeLink_env.h"
    (d / env).write_text((ROOT / env).read_text(encoding="utf-8"), encoding="utf-8")
    (d / "host" / "a64.h").write_text(A64_H, encoding="utf-8")
    (d / "host" / "hos.h").write_text(HOS_H, encoding="utf-8")
    (d / "host" / "fixture.c").write_text(FIXTURE.replace("@CUT@", mutex), encoding="utf-8")
    (d / "host" / "code_000.c").write_text(lifted, encoding="utf-8")
    (d / "host" / "oot_sound_queue.c").write_text((ROOT / "host" / "oot_sound_queue.c").read_text(encoding="utf-8"), encoding="utf-8")
    exe = d / "fixture"
    subprocess.run([cc, "-std=gnu11", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-unused-value", "-pthread"] +
                   [str(d / "host" / f) for f in ("fixture.c", "code_000.c", "oot_sound_queue.c")] + ["-o", str(exe)], check=True)
    return exe


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--cc", default="gcc")
    a = p.parse_args()
    lifted = text_checks()
    cc = shutil.which(a.cc) or shutil.which("gcc") or shutil.which("clang")
    if os.name == "nt" or not cc:
        print("SKIP: the mutex runs need a C compiler with pthreads")
        return
    source = (ROOT / "host" / "nn_os_sync.c").read_text(encoding="utf-8")
    mutex = "\n".join(block(source, m) for m in CUT)
    env = {k: v for k, v in os.environ.items() if k not in ("HOS_SOUND_QUEUE_LOCK", "HOS_MUTEX_TRACE")}
    with tempfile.TemporaryDirectory(prefix="sound-queue-") as tmp:
        exe = build(cc, Path(tmp), "real", mutex, lifted)
        for mode, extra in (("on", {}), ("off", {"HOS_SOUND_QUEUE_LOCK": "0"})):
            r = subprocess.run([str(exe), mode], env=dict(env, **extra), capture_output=True, text=True, timeout=120)
            print(r.stdout, end="")
            if r.returncode:
                raise SystemExit("FAIL (%s):\n%s" % (mode, r.stderr))
        for name, old, new in (("does not wait for the owner", "else mutex_lock(m, guest, lr);", "else m->count = 1;"),
                               ("says it did not wait", "return seen != NULL;", "return seen && 0;")):
            assert mutex.count(old) == 1, old
            exe = build(cc, Path(tmp), name.replace(" ", "-"), mutex.replace(old, new), lifted)
            r = subprocess.run([str(exe), "on"], env=env, capture_output=True, text=True, timeout=120)
            assert r.returncode == 1 and "FAIL:" in r.stderr, "a host lock that %s passed" % name
        print("PASS: a host lock that does not wait for the owner, or does not say it waited, fails")


if __name__ == "__main__":
    main()
