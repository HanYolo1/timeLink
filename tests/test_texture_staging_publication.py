"""Execute texture staging and both publication sites against separate host/device caches."""
import argparse
from pathlib import Path
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cxx", "{cxx}", "--headers", "{vulkan_headers}"]

ROOT = Path(__file__).resolve().parents[1]


def block(text, marker):
    start = text.index(marker)
    end = text.index("{", start) + 1
    depth = 1
    while depth:
        depth += (text[end] == "{") - (text[end] == "}")
        end += 1
    return text[start:end]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--source", type=Path, default=ROOT)
    p.add_argument("--headers", type=Path, required=True)
    p.add_argument("--cxx", default="g++")
    p.add_argument("--sanitize", action="store_true")
    a = p.parse_args()
    tex = (a.source / "gpu/vk/vk_texture.cpp").read_text(encoding="utf-8")
    vma = (a.source / "gpu/vk/vk_vma.cpp").read_text(encoding="utf-8")
    actual = block(tex, "struct Arena {") + ";\nstd::vector<Arena> arenas;\nconstexpr uint64_t kArena=kModelArena;\n"
    actual += block(tex, "struct Staging {") + ";\n" + block(tex, "Staging staging(")
    actual += "\n" + block(vma, "void flush_mapped_range(")
    astc = block(tex, "bool upload_astc_gpu(")
    # Diagnostic state now written by the complete gather prefix is production state too.
    marker = "thread_local const char* astc_fail ="
    start = tex.index(marker)
    actual += "\n" + tex[start:tex.index(";", start) + 1] + "\n"
    # The actual gather, publication and command-buffer request. Decoder shaders are outside this cache fixture.
    stop = astc.index("    const uint64_t align =", astc.index("    const uint64_t staged ="))
    astc = astc[:stop].replace("    vkCmdBindPipeline(cmd, VK_PIPELINE_BIND_POINT_COMPUTE, astc_pipe);", "    consume(cmd);")
    actual += "\n" + astc + "    (void)all; return true;\n}\n"
    actual = ("using mkwvk::UploadCopies;\nUploadCopies& copies_bg() { static UploadCopies c; return c; }\nbool copies_on() { return copies_bg().on(); }\n"
              "struct StagedRange { VmaAllocation allocation; uint64_t offset, bytes; };\nstd::vector<StagedRange> staged_bg;\n"
              "int64_t bg_bytes = 0;\n") + actual
    cpu = block(tex, "bool upload_inner(Texture& tex, const Ranges* dirty) {")
    start = cpu.index("                    if (!some) continue;")
    start = cpu.index("\n", start) + 1
    assert cpu[start:].startswith("                }")
    start = cpu.index("\n", start) + 1
    end = cpu.index("                copies.push_back(c);", start) + len("                copies.push_back(c);")
    # The publication site must remain after conversion workers joined and before a copy is queued.
    assert cpu.index("for (std::thread& t : pool) t.join();") < start < cpu.index("vkCmdCopyBufferToImage(upload_cmd(), buffer, tex.image", start)
    actual += "\nvoid cpu_slice(Staging st, uint64_t out_bytes) {\n    const bool in_bg = false;\n" + cpu[start:end] + "\n}\n"
    fixture = (ROOT / "tests/texture_staging_publication_test.cpp").read_text(encoding="utf-8").replace("/* ACTUAL */", actual)
    fixture = f'#include <atomic>\n#include <thread>\n#include "{(ROOT / "gpu/vk/upload_tune.h").as_posix()}"\n' + fixture
    # (the copies made in place here, as with RX_VK_UPLOAD_THREADS=0: tests/test_upload_copies.py has those handed over)
    fixture = f'#include "{(ROOT / "gpu/vk/upload_copies.h").as_posix()}"\n' + fixture
    with tempfile.TemporaryDirectory(prefix="texture-staging-") as temp:
        cpp, exe = Path(temp) / "fixture.cpp", Path(temp) / "fixture.exe"
        cpp.write_text(fixture, encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-O1", "-Wall", "-Wextra", "-Werror", "-Wno-missing-field-initializers",
                        "-I" + str(a.headers), *(["-fsanitize=address,undefined", "-fno-omit-frame-pointer", "-fno-pie", "-no-pie"] if a.sanitize else []),
                        str(cpp), "-o", str(exe)], check=True)
        for cache in ["coherent", "noncoherent"]:
            for case in ["cpu", "astc", "atom", "reuse", "multiple", "failure", "empty-range",
                         "small-fallback", "unmapped-fallback", "unmapped-both", "fallback-astc", "fallback-reuse"]:
                subprocess.run([str(exe), case, cache], check=True, timeout=15)


if __name__ == "__main__":
    main()
