/* (timelink) The recording of which lifted functions the game runs most (host/hot_record.c): what does not need the game, so that
   tests/test_hot_record.py runs it alone. The file it keeps, and nx2/hot_list.py reads:

       timeLink hot code 1
       seconds 1234
       f_80115c80 5678
       ...

   Addresses in the game and how often each was seen running: no game code. It stays on this PC (docs/development.md). */
#ifndef HOT_RECORD_H
#define HOT_RECORD_H
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define HOT_RECORD_HEAD "timeLink hot code 1"

/* The lifted functions by where their PC code starts, for hot_find. */
typedef struct { uintptr_t at; uint32_t fn; } HotFn;
static int hot_fn_order(const void *a, const void *b) {
    const HotFn *x = (const HotFn *)a, *y = (const HotFn *)b;
    return x->at < y->at ? -1 : x->at > y->at ? 1 : x->fn < y->fn ? -1 : x->fn > y->fn;
}
/* The index of the lifted function whose PC code starts at start, -1 when none does. */
static int64_t hot_find(const HotFn *fns, uint32_t n, uintptr_t start) {
    uint32_t lo = 0, hi = n;
    while (lo < hi) {
        const uint32_t mid = lo + (hi - lo) / 2;
        if (fns[mid].at < start) lo = mid + 1;
        else hi = mid;
    }
    return lo < n && fns[lo].at == start ? (int64_t)fns[lo].fn : -1;
}

/* How long to wait between two looks, so that looking stops a game thread for at most about 0.3% of its time: held_ns is
   what one look at a thread has cost it on average. 10 ms at least, a second at most. */
static uint32_t hot_wait_ms(uint64_t held_ns) {
    const uint64_t ms = held_ns * 1000 / 3 / 1000000;
    return ms < 10 ? 10 : ms > 1000 ? 1000 : (uint32_t)ms;
}

/* The recording in path added to seen (one count per function of addr, sorted) and *seconds. 0 when there is none or it is
   not one: seen and *seconds are then as they were. */
static int hot_load(const char *path, const uint32_t *addr, uint64_t *seen, uint32_t n, uint64_t *seconds) {
    FILE *f = fopen(path, "r");
    if (!f) return 0;
    char line[128];
    unsigned long long s = 0;
    if (!fgets(line, sizeof line, f) || strncmp(line, HOT_RECORD_HEAD, sizeof HOT_RECORD_HEAD - 1) ||
        !fgets(line, sizeof line, f) || sscanf(line, "seconds %llu", &s) != 1) {
        fclose(f);
        return 0;
    }
    *seconds += s;
    while (fgets(line, sizeof line, f)) {
        unsigned int a;
        unsigned long long k;
        if (sscanf(line, "f_%8x %llu", &a, &k) != 2) continue;
        uint32_t lo = 0, hi = n;
        while (lo < hi) {
            const uint32_t mid = lo + (hi - lo) / 2;
            if (addr[mid] < a) lo = mid + 1;
            else hi = mid;
        }
        if (lo < n && addr[lo] == a) seen[lo] += k;
    }
    fclose(f);
    return 1;
}

/* The recording written to path, whole: 0 when it could not be, and nothing at path changed is then the caller's to see to
   (hot_record.c writes beside it and renames). */
static int hot_write(const char *path, const uint32_t *addr, const uint64_t *seen, uint32_t n, uint64_t seconds) {
    FILE *f = fopen(path, "w");
    if (!f) return 0;
    fprintf(f, HOT_RECORD_HEAD "\nseconds %llu\n", (unsigned long long)seconds);
    for (uint32_t i = 0; i < n; i++)
        if (seen[i]) fprintf(f, "f_%08x %llu\n", (unsigned)addr[i], (unsigned long long)seen[i]);
    const int ok = !ferror(f);
    return fclose(f) == 0 && ok;
}
#endif
