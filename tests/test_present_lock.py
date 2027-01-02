"""Frame generation's presents move off the replay's queue while the game's submits wait for them (gpu/vk/present_lock.h).

vkQueuePresentKHR on the replay's queue holds that queue's lock. With DLSS Frame Gen 2x the render thread waited 5 to 10 ms a frame
there and the game fell from 60 to ~50 fps with the GPU half idle. The rule is run over made-up times (tests/present_lock_test.cpp),
and the source is read for what keeps it safe: the second queue is of the replay's own family, never the compute family's that hung
an RTX 5070 Ti, is there only for NVIDIA on Windows, and RX_VK_PRESENT_QUEUE=0 leaves it out."""
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def need(ok, what):
    if not ok:
        raise SystemExit("FAIL: " + what)


def body(text, head):
    at = text.index(head)
    return text[at:text.index("\n}", at)]


def main():
    main_cpp = (ROOT / "gpu/vk/vk_main.cpp").read_text(encoding="utf-8")
    replay = (ROOT / "gpu/vk/vk_replay.cpp").read_text(encoding="utf-8")
    make = body(main_cpp, "bool create_device() {")
    shared = make[make.index("const bool present_shared ="):]
    shared = shared[:shared.index(";")]
    for part in ("nvidia_windows", '!getenv("RX_VK_PRESENT_QUEUE")', "!presenter_wanted", "queueCount >= 2"):
        need(part in shared, "the second queue is asked for without " + part)
    need("vkGetDeviceQueue(dev.device, dev.queue_family, 1, &dev.present_queue)" in make,
         "the learned present queue is not the second one of the replay's family")
    out = body(replay, "static bool present_out(uint32_t index, std::unique_lock<std::mutex>& qk) {")
    need("dev.present_queue_supported && (!dev.present_queue_learned || presents_moved(call_t0))" in out,
         "presents go to the second queue before the submits are seen to wait")
    need(out.index("qk.unlock();\n        std::lock_guard pq(dev.present_queue_mu);") < out.index("vkQueuePresentKHR(dev.present_queue"),
         "the replay's queue lock is held over a present on the other queue")
    turn = body(replay, "void submit_turn() {")
    need(turn.index("try_lock()) return;") < turn.index("lock_clock()"), "a submit that did not wait reads the clock")
    submit = replay[replay.index("submit_turn();   //"):]
    need("std::lock_guard lk(dev.present_mu, std::adopt_lock);" in submit[:300], "the turn's lock is not let go with the submit")
    with tempfile.TemporaryDirectory() as tmp:
        exe = os.path.join(tmp, "present_lock_test")
        subprocess.run([os.environ.get("CXX", "c++"), "-std=c++17", "-Wall", "-Wextra", "-Werror",
                        str(ROOT / "tests/present_lock_test.cpp"), "-o", exe], check=True)
        run = subprocess.run([exe], capture_output=True, text=True)
        print(run.stdout.strip())
        need(run.returncode == 0, "the rule moves the presents at the wrong time")
    print("PASS: the presents move to the second queue only while the submits wait for them")


if __name__ == "__main__":
    main()
