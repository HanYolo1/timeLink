"""A draw that reads and writes the depth stays in its render pass when it shares no pixel with the pass's earlier draws
(RX_VK_DRAW_BOXES), no game or GPU: where a program's draws land and what it reads at its own pixel, from its SPIR-V
(gpu/vk/draw_shape.h); the boxes (gpu/vk/draw_box.h), by random models; the vertices' bounds and the rule (vk_draw.cpp); and the
GPU's writes of guest memory (gpu/vk/gpu_writes.h). --mutants: each break of the code below must be caught.

    python tests/test_draw_boxes.py [--cxx g++] [--mutants]
"""
import argparse
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VK = ROOT / "gpu" / "vk"


def between(text, start, end):
    at = text.index(start)
    return text[at:text.index(end, at)]


def block(text, start):
    at = text.index(start)
    return text[at:text.index("\n}", at) + 2] + "\n"


DRAW = (VK / "vk_draw.cpp").read_text(encoding="utf-8")
CUTS = {
    "draw_args.inc": between((VK / "vk_draw.h").read_text(encoding="utf-8"), "struct DrawArgs {", "/// A recording starts"),
    "mix.inc": block(DRAW, "inline uint64_t mix(uint64_t h, uint64_t v) {"),
    "box_model.inc": between(DRAW, "/// Whether the bytes the CPU reads there are the ones", "/// The first `words` words of a stage"),
    "apart_reads.inc": between(DRAW, "/// Whether each of the draw's reads of its depth target", "/// The pixels the draw can touch, where its program"),
    "apart_rule.inc": between(DRAW, "/// Whether a draw that reads and writes the pass's depth touches", "/// A draw that samples a target this pass already wrote, or writes"),
    "sampled_target.inc": block(DRAW, "bool writes_sampled_target("),
    "hazards.inc": block(DRAW, "uint16_t draw_hazards("),
}
TESTS = ("draw_box", "draw_apart", "draw_model", "gpu_writes")
MUTANTS = (   # (the test that must fail, the cut, the code, what it becomes)
    ("draw_apart", "apart_reads.inc", "if (own == frag.shape->own.end() || d.count != 1) return false;", "if (own == frag.shape->own.end()) continue;"),
    ("draw_apart", "apart_reads.inc", "- 1.0f) <= 1e-5f; };", "- 1.0f) <= 1e9f; };"),
    ("draw_apart", "apart_reads.inc", "at.depth->levels != 1 || ", ""),
    ("draw_apart", "apart_rule.inc", "if (!draw_boxes_on() || samples != (1u << 8)) { seen.loose = true; return; }",
     "if (!draw_boxes_on() || samples != (1u << 8)) return;"),
    ("draw_apart", "apart_rule.inc", "b.why == BOX_OK && ps.boxes.free(b.r)", "b.why == BOX_OK"),
    ("draw_apart", "apart_rule.inc", " || (ps.sampled_targets & writes & ~(1u << 8))) return false;", ") return false;"),
    ("draw_apart", "hazards.inc", "    if (draw_apart(p, s, at, writes, samples)) return writes;\n", ""),
    ("draw_model", "box_model.inc", "        !memory_gpu_wrote_after(gv, vb.size, m.done) && ", "        "),
    ("draw_model", "box_model.inc", "!memory_gpu_wrote_after(guest, size, memory_gpu_done()) && ", ""),
    ("draw_model", "box_model.inc", " && memory_mirrored(guest, size)", ""),
)


def check_sources():
    """The places outside the cuts that keep the boxes true."""
    begin = block(DRAW, "void begin_pass(")
    clear = block(DRAW, "void clear_depth_stencil(")
    draw = DRAW[DRAW.index("\nvoid draw(VkCommandBuffer cmd"):]
    memory = (VK / "vk_memory.cpp").read_text(encoding="utf-8")
    cache = (VK / "vk_progcache.cpp").read_text(encoding="utf-8")
    for ok, why in (
            ("ps.boxes.clear()" in begin, "a new pass keeps the boxes of the one before"),
            ("pass().boxes.loose = true" in clear, "a depth clear in the pass leaves no mark on its boxes"),
            (draw.index("box_args = &d, box_made = false;") < draw.index("draw_hazards(cmd, p, s, at, samples)")
             < draw.index("draw_box_note(p, s, at, writes, samples);"), "draw() does not ask for, then note, its own box"),
            ('getenv("RX_VK_PARALLEL")' in block(DRAW, "bool draw_boxes_on() {"), "boxes are on in a parallel replay"),
            ("gpu_written_pages.note(guest, size, mem_rec_value);" in block(memory, "void memory_stamp_gpu("),
             "a GPU write with a write-back is not noted"),
            ("gpu_written_pages.note(guest, size, GpuWrites::kNever);" in block(memory, "void memory_note_gpu_write("),
             "a GPU write with no write-back is not noted"),
            (cache.count("note_shape(") == 3, "the programs' shapes are not noted both when saved and when read")):
        if not ok:
            raise SystemExit("FAIL: " + why)


def build_and_run(cxx, tmp, name, cuts):
    folder = Path(tmp) / name[0]
    (folder / "cut").mkdir(parents=True)
    for cut, text in cuts.items():
        (folder / "cut" / cut).write_text(text, encoding="utf-8")
    exe = folder / "test.exe"
    made = subprocess.run([cxx, "-std=c++20", "-O1", "-pthread", "-I", str(folder), "-I", str(ROOT), "-I", str(ROOT / "tests"),
                           "-I", str(ROOT / "gpu" / "render"), "-o", str(exe), str(ROOT / "tests" / (name[1] + "_test.cpp"))],
                          capture_output=True, text=True)
    if made.returncode:
        raise SystemExit("FAIL: %s does not build:\n%s" % (name[1], made.stderr[:3000]))
    ran = subprocess.run([str(exe)], capture_output=True, text=True)
    return ran.returncode, name[1] + ": " + ran.stdout


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default="g++")
    parser.add_argument("--mutants", action="store_true")
    args = parser.parse_args()
    check_sources()
    with tempfile.TemporaryDirectory(prefix="draw-boxes-") as tmp, ThreadPoolExecutor(2) as pool:
        jobs = [pool.submit(build_and_run, args.cxx, tmp, (t, t), CUTS) for t in TESTS]
        failed = 0
        for job in jobs:
            code, out = job.result()
            failed |= code
            print(out, end="")
        if args.mutants:
            for i, (test, cut, was, now) in enumerate(MUTANTS):
                if CUTS[cut].count(was) != 1:
                    raise SystemExit("FAIL: mutant %d: its code is gone: %s" % (i, was))
                code, _ = build_and_run(args.cxx, tmp, ("mutant%d" % i, test), {**CUTS, cut: CUTS[cut].replace(was, now)})
                if not code:
                    failed = 1
                    print("FAIL: not caught:", was)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
