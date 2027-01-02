/* (timelink) HOS_HOT_RECORD=<file>: which of the game's lifted functions run most, recorded while the player plays, so that the
   next build of the game can compile those at -O2, together (nx2/hot_list.py, make_game.py's TIMELINK_HOT_RECORDING). Off unless
   set: the launcher sets it when its "Record the game's busiest code" is on.

   A player's tool, so it is made to cost little, unlike HOS_SAMPLE_ALL (mkw_glue.c), which stops every thread every 2 ms and
   unwinds and writes its stack meanwhile:
   - only the game's threads that ran since the last look are looked at, every 10 ms at most;
   - a thread is stopped only while its registers and the top of its stack are copied. Nothing that takes a lock is called
     meanwhile: what the copy means is worked out after the thread runs again;
   - the time threads were stopped is measured, and the looks get rarer when it would pass about 0.3% (hot_wait_ms).
   A sample counts when the thread was in the game's executable, for the innermost lifted function: the one running, or the one
   that called the helper that was. The counts go to the file every 30 s, added to those of the sessions before, until there is
   an hour of play in it. A build that was made with a recording doesn't record (TIMELINK_HOT_CODE, build.py): there the hot
   functions are inlined into each other, and the counts would be of other functions than the ones to list. */
#include "hos.h"
#include "hot_record.h"
#include <windows.h>

#ifndef HOT_SAVE_SECONDS   /* (tests/test_hot_record.py has less time) */
#define HOT_SAVE_SECONDS 30
#endif
enum { HOT_FULL_SECONDS = 3600, HOT_THREADS = 128 };

void hos_hot_record_start(void);

#if defined(TIMELINK_HOT_CODE)
void hos_hot_record_start(void) {
    const char *path = getenv("HOS_HOT_RECORD");
    if (path && *path) hos_log("hot code: this game was built with a recording already: nothing is recorded");
}
#elif defined(A64_MEM_ZERO)
void hos_hot_record_start(void) {}
#else
extern const uint32_t a64_fn_count;
extern const uint32_t a64_fn_addr[];
extern const A64Fn a64_fn_ptr[];
int hos_thread_handles(HANDLE *out, char (*names)[64], int max);   /* hos_thread.c */

static HotFn *fns;
static uint64_t held_total, held_max, looks;   /* (the time threads were stopped, ns; how many times) */

typedef struct { DWORD id; HANDLE h; uint64_t ran; int listed; } HotThread;
static HotThread threads[HOT_THREADS];
static int nthreads;

#ifdef _WIN32
/* ---- one look at a thread: the index of the lifted function it is in, -1 when it is in none ---- */
static uint64_t thread_ran(const HotThread *t) {   /* (in CPU cycles) */
    ULONG64 c = 0;
    if (QueryThreadCycleTime(t->h, &c)) return c;
    /* (Wine has no such count: the thread's time, in 100 ns, as a 4 GHz CPU's cycles) */
    FILETIME made, ended, kernel, user;
    if (!GetThreadTimes(t->h, &made, &ended, &kernel, &user)) return 0;
    return ((((uint64_t)kernel.dwHighDateTime << 32) | kernel.dwLowDateTime) + (((uint64_t)user.dwHighDateTime << 32) | user.dwLowDateTime)) * 400;
}
#define HOT_RAN_ENOUGH 100000   /* (cycles: some 20 us) */

static int64_t lifted_at(uintptr_t pc, uintptr_t exe) {
    DWORD64 image = 0;
    const PRUNTIME_FUNCTION f = RtlLookupFunctionEntry(pc, &image, NULL);
    return f && image == exe ? hot_find(fns, a64_fn_count, (uintptr_t)image + f->BeginAddress) : -1;
}
/* Whether the code before pc is a call, as it is for every return address: what is left on the stack of earlier calls' data
   seldom is. pc is in the executable's code (lifted_at found its function). */
static int after_call(uintptr_t pc) {
    const uint8_t *p = (const uint8_t *)pc;
    if (p[-5] == 0xe8) return 1;
    for (int n = 2; n <= 7; n++)   /* (call r/m64: ff /2, with its prefix, SIB byte and displacement) */
        if (p[-n] == 0xff && (p[-n + 1] >> 3 & 7) == 2) return 1;
    return 0;
}
static int64_t look(const HotThread *t) {
    static uintptr_t stack[512];
    static uintptr_t exe;
    if (!exe) exe = (uintptr_t)GetModuleHandleA(NULL);
    SIZE_T got = 0;
    CONTEXT c;
    memset(&c, 0, sizeof c);
    c.ContextFlags = CONTEXT_CONTROL;
    const int64_t t0 = hos_now_ns();
    if (SuspendThread(t->h) == (DWORD)-1) return -1;
    /* (nothing here takes a lock this process's threads may hold: three calls into the kernel) */
    const BOOL ok = GetThreadContext(t->h, &c);
    if (ok) {   /* (as much of the top 4 KB as its page and the next hold) */
        const SIZE_T page = 4096 - (c.Rsp & 4095);
        if (!ReadProcessMemory(GetCurrentProcess(), (const void *)c.Rsp, stack, sizeof stack, &got) &&
            !ReadProcessMemory(GetCurrentProcess(), (const void *)c.Rsp, stack, page, &got)) got = 0;
    }
    ResumeThread(t->h);
    const uint64_t held = (uint64_t)(hos_now_ns() - t0);
    held_total += held;
    looks++;
    if (held > held_max) held_max = held;
    if (!ok) return -1;
    DWORD64 image = 0;
    const PRUNTIME_FUNCTION f = RtlLookupFunctionEntry(c.Rip, &image, NULL);
    if (image != exe || !f) return -1;   /* (in Windows, a driver or the renderer: waiting, or not the game's code) */
    int64_t fn = hot_find(fns, a64_fn_count, (uintptr_t)image + f->BeginAddress);
    for (SIZE_T i = 0; fn < 0 && i < got / sizeof *stack; i++) {
        fn = lifted_at(stack[i], exe);
        if (fn >= 0 && !after_call(stack[i])) fn = -1;
    }
    return fn;
}
static HANDLE thread_open(DWORD id) {
    return OpenThread(THREAD_SUSPEND_RESUME | THREAD_GET_CONTEXT | THREAD_QUERY_INFORMATION, FALSE, id);
}
#define thread_close(h) CloseHandle(h)
#else
#include <time.h>
#include <unwind.h>
int hos_sample_thread(int tid, uintptr_t *pcs, int max);   /* (host/posix/prof.c: taken by a signal, inside the thread) */
struct dwarf_eh_bases { void *tbase, *dbase, *func; };
extern const void *_Unwind_Find_FDE(void *pc, struct dwarf_eh_bases *bases);

static uint64_t thread_ran(const HotThread *t) {   /* (in ns: the thread's own CPU clock, as pthread_getcpuclockid makes it) */
    struct timespec ts;
    if (clock_gettime((clockid_t)((~(unsigned)t->id << 3) | 6), &ts)) return 0;
    return (uint64_t)ts.tv_sec * 1000000000u + (uint64_t)ts.tv_nsec;
}
#define HOT_RAN_ENOUGH 20000

static int64_t look(const HotThread *t) {
    uintptr_t pcs[16];
    const int64_t t0 = hos_now_ns();
    const int n = hos_sample_thread((int)t->id, pcs, 16);
    const uint64_t held = (uint64_t)(hos_now_ns() - t0);
    if (n <= 0) return -1;
    held_total += held;
    looks++;
    if (held > held_max) held_max = held;
    extern const char __executable_start[], etext[];
    if (pcs[0] < (uintptr_t)__executable_start || pcs[0] >= (uintptr_t)etext) return -1;
    for (int i = 0; i < n; i++) {
        struct dwarf_eh_bases b = {0};
        if (!_Unwind_Find_FDE((void *)(pcs[i] - (i ? 1 : 0)), &b)) continue;
        const int64_t fn = hot_find(fns, a64_fn_count, (uintptr_t)b.func);
        if (fn >= 0) return fn;
    }
    return -1;
}
static HANDLE thread_open(DWORD id) { (void)id; return NULL; }
#define thread_close(h) ((void)(h))
#endif

/* The game's threads now: new ones opened, ended ones closed. */
static void list_threads(void) {
    static HANDLE gh[1024];
    static char names[1024][64];
    const int n = hos_thread_handles(gh, names, 1024);
    for (int i = 0; i < nthreads; i++) threads[i].listed = 0;
    for (int k = 0; k < n; k++) {
        const DWORD id = GetThreadId(gh[k]);
        int i = 0;
        if (!id || id == GetCurrentThreadId()) continue;
        while (i < nthreads && threads[i].id != id) i++;
        if (i == nthreads) {
            if (nthreads == HOT_THREADS) break;
            HotThread t = {id, thread_open(id), 0, 1};
#ifdef _WIN32
            if (!t.h) continue;
#endif
            t.ran = thread_ran(&t);
            threads[nthreads++] = t;
        }
        threads[i].listed = 1;
    }
    for (int i = 0; i < nthreads;)
        if (threads[i].listed) i++;
        else {
            thread_close(threads[i].h);
            threads[i] = threads[--nthreads];
        }
}

static DWORD WINAPI hot_thread(void *p) {
    const char *path = (const char *)p;
    const uint32_t n = a64_fn_count;
    uint64_t *seen = (uint64_t *)calloc(n, sizeof *seen);
    char next[1024];
    fns = (HotFn *)malloc(n * sizeof *fns);
    if (!seen || !fns || snprintf(next, sizeof next, "%s.new", path) >= (int)sizeof next) {
        hos_log("hot code: not recording (no memory, or the path is too long)");
        return 0;
    }
    for (uint32_t i = 0; i < n; i++) fns[i] = (HotFn){(uintptr_t)a64_fn_ptr[i], i};
    qsort(fns, n, sizeof *fns, hot_fn_order);
    uint64_t before = 0;
    hot_load(path, a64_fn_addr, seen, n, &before);
    if (before >= HOT_FULL_SECONDS) {
        hos_log("hot code: the recording has %llu minutes of play, which is enough: nothing more is recorded", (unsigned long long)before / 60);
        return 0;
    }
    hos_log("hot code: recording which of the game's code runs most (%llu minutes so far)", (unsigned long long)before / 60);
    /* (ahead of the game's threads: a thread this one stopped must not wait for another to give up its core) */
    SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_HIGHEST);
    const int64_t t0 = hos_now_ns();
    int64_t listed = 0, saved = t0;
    uint64_t counted = 0;
    int said = 0, failed = 0;
    for (;;) {
        Sleep(hot_wait_ms(looks ? held_total / looks : 0));
        int64_t now = hos_now_ns();
        if (now - listed > 1000000000) {
            list_threads();
            listed = now;
        }
        for (int i = 0; i < nthreads; i++) {
            const uint64_t ran = thread_ran(&threads[i]);
            if (ran < threads[i].ran + HOT_RAN_ENOUGH) continue;
            threads[i].ran = ran;
            const int64_t fn = look(&threads[i]);
            if (fn >= 0) seen[fn]++, counted++;
        }
        now = hos_now_ns();
        if (now - saved < (int64_t)HOT_SAVE_SECONDS * 1000000000) continue;
        saved = now;
        const uint64_t seconds = before + (uint64_t)(now - t0) / 1000000000;
        const int ok = hot_write(next, a64_fn_addr, seen, n, seconds) && MoveFileExA(next, path, MOVEFILE_REPLACE_EXISTING);
        if (!ok && !failed++) hos_log("hot code: the recording could not be written");
        const int full = seconds >= HOT_FULL_SECONDS;
        /* (what it costs, in the first minute and then every ten) */
        if (said++ % 20 == 0 || full)
            hos_log("hot code: %llu minutes recorded, %llu samples this session; the game's threads stopped for %.1f us a look, "
                    "%.0f at most, a look every %u ms: %.2f%% of a busy thread's time", (unsigned long long)seconds / 60,
                    (unsigned long long)counted, looks ? held_total / 1e3 / looks : 0.0, held_max / 1e3,
                    hot_wait_ms(looks ? held_total / looks : 0),
                    looks ? held_total / 1e4 / looks / hot_wait_ms(held_total / looks) : 0.0);
        if (full) {
            hos_log("hot code: that is enough: recording stopped. Build the game again to use it");
            return 0;
        }
    }
}

void hos_hot_record_start(void) {
    const char *path = getenv("HOS_HOT_RECORD");
    if (!path || !*path) return;
    const HANDLE h = CreateThread(NULL, 0, hot_thread, (void *)path, 0, NULL);
    if (h) CloseHandle(h);
    else hos_log("hot code: not recording (no thread)");
}
#endif
