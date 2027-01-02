"""A fixed frame generation multiplier empties a presentation queue that stays full (gpu/vk/vk_framegen.cpp full_queue_note).

DLSS Frame Gen 2x at 60 game frames a second gives a 120 Hz stream exactly what it takes, so a queue once full (a load, a slow frame)
stays full and every frame waits in it: 54 ms from the hand-over to the present against 26. The shipped rule is run in a closed loop:
a game at 60, a display that takes 120 a second through a queue of 3, a hold-up at the start that fills it. With the rule the waits
end within two seconds, at the cost of a few made frames, and none is left out after; without it they never end. A display with room,
and presents that are slow now and then, lose nothing.
"""
import os
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

LOOP = r"""
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <deque>
@RULE@
struct Out { int dropped = 0, late_dropped = 0; double wait_ms = 0; };
Out run(bool rule, double takes, double slow_every) {
    constexpr double s = 1e9;
    std::deque<double> queue;   // (when each queued frame is taken)
    FullQueue q;
    bool drain = false;
    double now = s, last_taken = s;
    Out o;
    int n = 0;
    for (int set = 0; set < 1200; set++) {
        now = std::max(now, s + set * s / 60);
        for (int k = 0; k < 2; k++) {
            if (k == 0 && drain) { drain = false; o.dropped++, o.late_dropped += set > 240; continue; }
            if (k == 1) now = std::max(now, s + set * s / 60 + s / 120);
            const double t = now;
            while (!queue.empty() && queue.front() <= now) queue.pop_front();
            if (queue.size() >= 3) now = queue.front(), queue.pop_front();   // (no image free: the call waits)
            if (slow_every && ++n % (int)slow_every == 0) now += 6e6;
            last_taken = std::max(last_taken + s / takes, now);
            if (set == 0 && k == 0) last_taken += 50e6;   // (the hold-up)
            queue.push_back(last_taken);
            if (set >= 900) o.wait_ms += (now - t) / 1e6 / 600;
            if (full_queue_note(q, (int64_t)now, (int64_t)(now - t)) && rule) drain = true;
        }
    }
    return o;
}
int main() {
    const Out with = run(true, 120, 0), without = run(false, 120, 0), room = run(true, 1000, 0), slow = run(true, 1000, 7);
    std::printf("full queue: %.1f ms a present without the rule, %.1f with it (%d made frames left out, %d of them after 4 s)\n",
                without.wait_ms, with.wait_ms, with.dropped, with.late_dropped);
    return !(without.wait_ms > 5 && with.wait_ms < 1 && with.dropped > 0 && with.dropped <= 6 && !with.late_dropped &&
             !room.dropped && !slow.dropped);
}
"""


def main():
    text = (ROOT / "gpu/vk/vk_framegen.cpp").read_text(encoding="utf-8")
    rule = re.search(r"constexpr int kFullPresents.*?\nbool full_queue_note\(.*?\n\}\n", text, re.S)
    if not rule:
        raise SystemExit("FAIL: full_queue_note not found")
    for part in ("if (drain && !s.auto_timed && !s.first && j.set->made > 0) s.first = 1, s.shown--, stat.caught++;",
                 "if (full_queue_note(full_queue, end, end - t) && !drain_off) drain = true;"):
        if part not in text:
            raise SystemExit("FAIL: display_main lacks: " + part)
    with tempfile.TemporaryDirectory() as tmp:
        src, exe = Path(tmp) / "drain.cpp", Path(tmp) / "drain"
        src.write_text(LOOP.replace("@RULE@", rule.group(0)), encoding="utf-8")
        subprocess.run([os.environ.get("CXX", "c++"), "-std=c++17", "-Wall", "-Wextra", "-Werror", str(src), "-o", str(exe)], check=True)
        if subprocess.run([str(exe)]).returncode:
            raise SystemExit("FAIL: the queue is not emptied, or made frames are left out for nothing")
    print("PASS: a full presentation queue is emptied a made frame at a time")


if __name__ == "__main__":
    main()
