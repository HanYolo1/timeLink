"""The texture uploads' copies are made beside the render thread and are done before the GPU is given the work that reads them
(gpu/vk/upload_copies.h).

The class is run (tests/upload_copies_test.cpp), and the source is read for what the copies rest on: the wait comes before a recording's
uploads are ended, only storage read in place is left to other threads (the scratch is the next upload's too), nothing that looks at the
texels afterwards (a sparse image, a widened or decoded one) is, and a parallel replay's segments make theirs in place."""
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
    tex = (ROOT / "gpu/vk/vk_texture.cpp").read_text(encoding="utf-8")
    replay = (ROOT / "gpu/vk/vk_replay.cpp").read_text(encoding="utf-8")
    need("texture_copies_wait();" in body(tex, "bool texture_uploads_recorded() {"), "a recording's uploads end before their copies are done")
    submit = body(replay, "void submit_recording(Recording& r,")
    need(submit.index("texture_uploads_recorded()") < submit.index("vkEndCommandBuffer(r.upload)") < submit.index("submit_turn();"),
         "a recording is submitted without the wait")
    wait = body(tex, "void texture_copies_wait() {")
    need(wait.index("copies_bg().wait();") < wait.index("flush_mapped_range("), "the staging is flushed before the copies are done")
    need("!par_active.load(std::memory_order_relaxed) && copies_bg().on()" in tex, "a parallel replay's segments hand their copies over")
    need("if (src && src != scratch.data() && blocks == out && !tex.sparse && " in tex,
         "an upload read from the scratch, or looked at after, is left to another thread")
    with tempfile.TemporaryDirectory() as tmp:
        exe = str(Path(tmp) / "t.exe")
        subprocess.run([os.environ.get("CXX", "g++"), "-std=c++20", "-O1", "-Wall", "-Wextra", "-pthread",
                        str(ROOT / "tests/upload_copies_test.cpp"), "-o", exe], check=True)
        subprocess.run([exe], check=True, timeout=120)
    print("PASS: texture copies beside the render thread, done before the submit")


if __name__ == "__main__":
    main()
