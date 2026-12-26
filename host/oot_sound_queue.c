/* (timelink) The sound stop queue's adder runs under the queue's own lock (the crash entering adult Lost Woods).

   A module of the game's sound manager keeps a queue of sounds to stop: the count of nodes queued (+0x128), its room
   (+0x12c), the queued nodes (+0x130) and a list of free ones (+0x138), under the module's nn::os mutex (+0x30). Its update
   (f_83330fc0, from the sound job, on a worker thread or the main one) locks the mutex, stops each queued sound, puts the
   nodes back on the free list and empties the queue; its other users (f_833315a0, f_83331770, f_83331f10) lock it too. The
   adder, f_833316a0 (a sound to stop, from an actor's teardown through f_83376f60), takes a free node, writes it and appends
   it with no lock at all. Run while another thread's update walks the queue, the update read a node the adder had not written
   yet (0xc0000005, the read of guest 0 with 0x83331040 on top of the guest stack), or the free list lost a node and the adder
   wrote through a null one.

   nx2/oot_patches.py (patch_sound_queue) has the lifted f_833316a0 call this with the game's own adder, which then runs with
   the mutex held, as the update does. The mutex is recursive for its thread, so an adder reached from inside the update does
   not block itself. An adder that found the mutex owned by another thread is the overlap that ran unguarded before: counted,
   and logged at the 1st, 10th, 100th ... of them, after the unlock.

   HOS_SOUND_QUEUE_LOCK=0: no lock, as shipped.

   Ported from Longshot 0bedaaad (https://git.magicbean.dev/MagicBeanDev/Longshot/pulls/3474, GPL-3.0), by llun, whose fix is
   in Rust. */
#include "hos.h"
#include <stdlib.h>
#include "../gpu/vk/compat/timeLink_env.h"   /* (env_value_off: the switches' one rule) */

enum { QUEUE_MUTEX = 0x30 };   /* (the module's nn::os::MutexType) */

static int lock_on(void) {
    static volatile int mode = -1;
    int m = __atomic_load_n(&mode, __ATOMIC_ACQUIRE);
    if (m < 0) {
        const char *e = getenv("HOS_SOUND_QUEUE_LOCK");
        const int want = !(e && env_value_off(e));
        if (__atomic_compare_exchange_n(&mode, &m, want, 0, __ATOMIC_ACQ_REL, __ATOMIC_ACQUIRE)) {
            m = want;
            if (!want) hos_log("sound queue: HOS_SOUND_QUEUE_LOCK=0: the stop queue's adder runs with no lock, as shipped");
        }
    }
    return m;
}
static int power_of_ten(uint64_t n) {
    while (n >= 10 && n % 10 == 0) n /= 10;
    return n == 1;
}

/* f_833316a0(x0 the module, ...): the game's adder with the queue's mutex held */
void hos_oot_sound_queue_add(Ctx *c, A64Fn game) {
    const uint64_t module = c->x[0], lr = c->x[30];   /* (the adder changes both: kept for the unlock) */
    if (!module || !lock_on()) { game(c); return; }
    const uint64_t mutex = module + QUEUE_MUTEX;
    const int64_t t0 = hos_now_ns();
    const int waited = hos_guest_mutex_lock(mutex, lr);
    const uint64_t us = (uint64_t)(hos_now_ns() - t0) / 1000;
    game(c);
    hos_guest_mutex_unlock(mutex, lr);
    static uint64_t adds, waits, longest;
    const uint64_t n = __atomic_add_fetch(&adds, 1, __ATOMIC_RELAXED);
    if (!waited) return;
    uint64_t top = __atomic_load_n(&longest, __ATOMIC_RELAXED);
    while (us > top && !__atomic_compare_exchange_n(&longest, &top, us, 1, __ATOMIC_RELAXED, __ATOMIC_RELAXED)) {}
    const uint64_t w = __atomic_add_fetch(&waits, 1, __ATOMIC_RELAXED);
    if (power_of_ten(w))
        hos_log("sound queue: the stop queue's adder found its lock owned by another thread %llu times in %llu adds, the longest "
                "wait %llu us: it waited, where the game's own adder ran on",
                (unsigned long long)w, (unsigned long long)n, (unsigned long long)(us > top ? us : top));
}
