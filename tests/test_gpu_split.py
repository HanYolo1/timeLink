"""The GPU's time of a frame told apart (gpu/vk/gpu_split.h), and the card's state beside it (gpu/vk/vk_gpu_state.cpp).

"GPU time a frame" left the time between recordings unsaid, so a game under 60 fps at 12-15 ms of it could not be explained from a
log. The split is run over made-up times (tests/gpu_split_test.cpp), and the source is read for what it needs: frame generation's
recording marked as its own and every slot's mark cleared when it is used again, each timestamp pair read only once it was written,
NVML and Windows' counters loaded from
System32 alone and asked off the replay's thread. tests/gpu_programs_test.cpp: whose work the GPU does (gpu/vk/gpu_programs.h)."""
import os
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def need(ok, what):
    if not ok:
        raise SystemExit("FAIL: " + what)


def main():
    replay = (ROOT / "gpu/vk/vk_replay.cpp").read_text(encoding="utf-8")
    need("Recording& g = begin_recording(value + 1);\n            g.framegen = true;" in replay, "frame generation's recording is not marked")
    need(replay.count("r.framegen = false;") == 2, "a slot used again keeps the mark of its last recording")
    need("if (span_pending[r.slot]) span_pending[r.slot] = false, st_upscaler_ns +=" in replay, "the upscaler's span is read unasked")
    present = replay[replay.index("void present_image("):]
    need(present.index("vkWaitForFences(dev.device, 1, &f.done") < present.index("if (copy_pending[slot])") <
         present.index("vkCmdResetQueryPool(f.cmd, copy_pool"), "a copy's timestamps are read before the copy is done")
    temporal = (ROOT / "gpu/vk/vk_temporal.cpp").read_text(encoding="utf-8")
    need("if (timed) gpu_upscaler_end(cmd);" in temporal, "the upscaler's span is ended without having begun")
    state = (ROOT / "gpu/vk/vk_gpu_state.cpp").read_text(encoding="utf-8")
    need('LoadLibraryExA("nvml.dll", nullptr, LOAD_LIBRARY_SEARCH_SYSTEM32)' in state, "nvml.dll is not taken from System32 alone")
    need("jobs_push([] {" in state and "RX_VK_GPU_STATE" in state, "NVML is asked on the replay's thread, or cannot be turned off")
    need('LoadLibraryExA("pdh.dll", nullptr, LOAD_LIBRARY_SEARCH_SYSTEM32)' in state, "pdh.dll is not taken from System32 alone")
    need("if (items[i].szName && (" in state, "PDH counter item with null szName is not guarded")
    with tempfile.TemporaryDirectory() as tmp:
        for name in ("gpu_split_test", "gpu_programs_test"):
            exe = os.path.join(tmp, name)
            subprocess.run([os.environ.get("CXX", "c++"), "-std=c++17", "-Wall", "-Wextra", "-Werror",
                            str(ROOT / ("tests/" + name + ".cpp")), "-o", exe], check=True)
            run = subprocess.run([exe], capture_output=True, text=True)
            print(run.stdout.strip())
            need(run.returncode == 0, "the GPU's time or work is told apart wrongly (" + name + ")")
    print("PASS: the GPU's time told apart, and the card's state asked safely")


if __name__ == "__main__":
    main()
