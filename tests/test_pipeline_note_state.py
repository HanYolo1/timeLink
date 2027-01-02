# SPDX-License-Identifier: GPL-3.0-or-later
"""The pipeline notes (timeLink_pipelines.bin) keep what a pipeline is made from and nothing else: 360 bytes a note, where each
held the whole NvnState, 27,144 bytes of it.

Checked with the renderer's own functions (vk_draw.h NoteState and PipeNote; vk_draw.cpp pipeline_key, build_graphics,
pipeline_note, pipe_notes_read, pipe_notes_refs, pipe_notes_carry_over) and the creation of the pipeline intercepted, without a
GPU: draw states with every byte random give the same key, and the same create info, from the state itself, from a note of an
earlier build carried over to this form, and from a note written and read in this form. With and without each extended dynamic
state, for ordinary, mesh and mesh fallback programs, whole pipelines and libraries. A value build_graphics or pipeline_key
starts to read and NoteState does not hold fails it.

python -I -B tests/test_pipeline_note_state.py --cxx g++ --headers <Vulkan include>
"""
import argparse
from pathlib import Path
import subprocess
import tempfile

RUN_ALL_ARGS = ["--cxx", "{cxx}", "--headers", "{vulkan_headers}"]
ROOT = Path(__file__).resolve().parents[1]

HEAD = r"""
#define _CRT_SECURE_NO_WARNINGS
#include <vulkan/vulkan.h>
#include <algorithm>
#include <atomic>
#include <chrono>
#include <cstddef>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <filesystem>
#include <memory>
#include <mutex>
#include <random>
#include <string>
#include <thread>
#include <unordered_set>
#include <vector>
#ifdef _WIN32
#include <io.h>
#else
#include <unistd.h>
#define _fseeki64 fseeko
#define _ftelli64 ftello
#define _fileno fileno
#define _chsize_s ftruncate
#endif
#ifndef __clang__
#define _Static_assert static_assert   // (rx_nvn.h, a C header: clang takes C's word in C++, g++ does not)
#endif
#include "vk_state.h"
using namespace mkwvk;

namespace Shader {
struct Info {
    struct Loads {
        uint32_t mask = 0;
        bool Generic(uint32_t i) const { return (mask & (1u << i)) != 0; }
    } loads;
    bool stores_frag_color[8]{};
    uint32_t frag_color_components[8]{};
};
}
struct Stage {
    VkShaderStageFlagBits vk_stage;
    VkShaderModule module = VK_NULL_HANDLE;
    Shader::Info info{};
};
struct Program {
    uint64_t key = 1, variant = 2;
    bool mesh = false, fallback = false;
    std::vector<Stage> stages;
    VkPipelineLayout layout = VK_NULL_HANDLE;
};
struct Texture;
struct NoteRef {
    uint64_t key = 0, prog = 0, variant = 0;
    int64_t at = 0;
    uint32_t vattr[16]{};
    uint8_t color_types[8]{};
};
struct {
    bool vertex_divisor = true, eds3_clamp = false, eds3_polygon = false;
    bool provoking_vertex = true, eds3_a2c = false, eds3_blend = false;
    bool task_mesh_fallback = false;
    VkPhysicalDeviceProperties props{};
    VkDriverId driver_id = VK_DRIVER_ID_INTEL_OPEN_SOURCE_MESA;
    VkPhysicalDevice physical = VK_NULL_HANDLE;
} dev;
void logf(const char*, ...) {}
bool env_on(const char*) { return false; }
void pin_subgroup(VkPipelineShaderStageCreateInfo&) {}
// (every value kept apart, so that a value lost is seen)
VkFormat vertex_format(int fmt) { return (VkFormat)fmt; }
VkFormat supported_vertex_format(VkFormat fmt) { return fmt; }
bool no_a2c() { return false; }
VkBlendFactor blend_factor(int f) { return (VkBlendFactor)f; }
VkBlendOp blend_op(int o) { return (VkBlendOp)o; }
bool depth_aspect(VkFormat) { return true; }
bool has_stencil(VkFormat) { return true; }
bool gpl_libs_cached() { return false; }
bool driver_faults_on() { return false; }
bool program_modules_dropped(const Program&) { return false; }
namespace driver_faults {
struct Quarantine {
    enum { kReady, kBusy, kFaulted };
    int begin(uint64_t, bool) { return kReady; }
    bool end(uint64_t, bool) { return false; }
};
}
driver_faults::Quarantine& fault_quarantine() { static driver_faults::Quarantine q; return q; }
std::string driver_faults_path() { return {}; }
void driver_fault_note(uint64_t) {}
constexpr VkResult kDriverFault = static_cast<VkResult>(-77);
bool driver_cache_only = false, quick_build = false, gate_busy = false, slow_full_build = false;
int test_slow_ms() { return 0; }
VkPipelineCache pcache = VK_NULL_HANDLE, driver_ask_cache = VK_NULL_HANDLE;
uint64_t pcache_built_since_save = 0, st_pipelines = 0, st_pipeline_us = 0;
VKAPI_ATTR void VKAPI_CALL vkGetPhysicalDeviceProperties2(VkPhysicalDevice, VkPhysicalDeviceProperties2*) {}
bool formats_ok(uint32_t, const uint32_t*, uint32_t, uint32_t) { return true; }

std::vector<uint64_t> seen;   // (the create info asked for, field by field)
template <class... T> void put(T... v) { (seen.push_back((uint64_t)v), ...); }
VkResult graphics_with(VkPipelineCache, const VkGraphicsPipelineCreateInfo* ci, VkPipeline* out) {
    put(ci->flags, ci->stageCount, (uintptr_t)ci->layout);
    for (uint32_t i = 0; i < ci->stageCount; i++) put(ci->pStages[i].stage);
    if (const auto* vi = ci->pVertexInputState) {
        put(1, vi->vertexBindingDescriptionCount, vi->vertexAttributeDescriptionCount);
        for (uint32_t i = 0; i < vi->vertexBindingDescriptionCount; i++) {
            const auto& b = vi->pVertexBindingDescriptions[i];
            put(b.binding, b.stride, b.inputRate);
        }
        for (uint32_t i = 0; i < vi->vertexAttributeDescriptionCount; i++) {
            const auto& a = vi->pVertexAttributeDescriptions[i];
            put(a.location, a.binding, a.format, a.offset);
        }
        if (const auto* d = (const VkPipelineVertexInputDivisorStateCreateInfoEXT*)vi->pNext)
            for (uint32_t i = 0; i < d->vertexBindingDivisorCount; i++)
                put(d->pVertexBindingDivisors[i].binding, d->pVertexBindingDivisors[i].divisor);
    }
    if (const auto* ia = ci->pInputAssemblyState) put(2, ia->topology, ia->primitiveRestartEnable);
    if (const auto* rs = ci->pRasterizationState)
        put(3, rs->depthClampEnable, rs->rasterizerDiscardEnable, rs->polygonMode, rs->cullMode, rs->frontFace, rs->depthBiasEnable,
            rs->lineWidth);
    if (const auto* ms = ci->pMultisampleState)
        put(4, ms->rasterizationSamples, ms->sampleShadingEnable, ms->alphaToCoverageEnable, ms->alphaToOneEnable);
    if (const auto* ds = ci->pDepthStencilState)
        put(5, ds->depthTestEnable, ds->depthWriteEnable, ds->depthCompareOp, ds->stencilTestEnable);
    if (const auto* bs = ci->pColorBlendState) {
        put(6, bs->attachmentCount, bs->logicOpEnable, bs->logicOp);
        for (uint32_t i = 0; i < bs->attachmentCount; i++) {
            const auto& b = bs->pAttachments[i];
            put(b.blendEnable, b.srcColorBlendFactor, b.dstColorBlendFactor, b.colorBlendOp, b.srcAlphaBlendFactor,
                b.dstAlphaBlendFactor, b.alphaBlendOp, b.colorWriteMask);
        }
    }
    for (uint32_t i = 0; i < ci->pDynamicState->dynamicStateCount; i++) put(ci->pDynamicState->pDynamicStates[i]);
    const auto* ri = (const VkPipelineRenderingCreateInfo*)ci->pNext;
    put(7, ri->colorAttachmentCount, ri->depthAttachmentFormat, ri->stencilAttachmentFormat);
    for (uint32_t i = 0; i < ri->colorAttachmentCount; i++) put(ri->pColorAttachmentFormats[i]);
    *out = reinterpret_cast<VkPipeline>(uintptr_t{1});
    return VK_SUCCESS;
}

std::string notes_path;
std::string pipe_notes_path() { return notes_path; }
uint64_t program_cache_stamp() { return 0x1234567890ABCDEFull; }
std::mutex note_mu;
FILE* note_file = nullptr;
std::unordered_set<uint64_t> noted;
"""

MAIN = r"""
int failures = 0;
void check(bool ok, const char* what) {
    if (!ok && failures++ < 20) std::printf("FAIL %s\n", what);
}
/// What an earlier build kept of a pipeline
struct WholeNote {
    uint64_t key, prog, variant;
    uint32_t topo, n, samples, depth_format, has_depth;
    uint32_t color_format[8];
    NvnState s;
};
struct Draw {
    std::unique_ptr<NvnState> s;
    Targets at{};
    VkPrimitiveTopology topo;
    uint64_t key = 0;
};
std::mt19937_64 rng(20261227);
Draw random_draw(uint64_t key) {
    Draw d;
    d.s = std::make_unique<NvnState>();
    // (every byte: textures, buffers, matrices of viewports, the lot; then the few whose values have a range)
    auto* bytes = (unsigned char*)d.s.get();
    for (size_t i = 0; i < sizeof(NvnState); i++) bytes[i] = (unsigned char)rng();
    NvnState& s = *d.s;
    const uint64_t bits = rng();
    const bool flags[] = {(bits & 1) != 0, (bits & 2) != 0, (bits & 4) != 0, (bits & 8) != 0, (bits & 16) != 0};
    std::memcpy(&s.has_prog, &flags[0], 1), std::memcpy(&s.restart, &flags[1], 1), std::memcpy(&s.depth_clamp, &flags[2], 1);
    std::memcpy(&s.raster_discard, &flags[3], 1), std::memcpy(&s.render_enabled, &flags[4], 1);
    s.prog.nstage = 2;
    s.nvattr = (int)(rng() % 17);
    s.ms.a2c = rng() & 1;
    for (int i = 0; i < 16; i++) s.vstream[i].divisor = (uint32_t)(rng() % 4);
    d.at.n = (int)(rng() % 9);
    d.at.samples = (VkSampleCountFlagBits)(1u << rng() % 4);
    for (int i = 0; i < 8; i++) d.at.color_format[i] = (VkFormat)(rng() % 100);
    d.at.depth_format = (VkFormat)(rng() % 130), d.at.depth = rng() & 1 ? (Texture*)1 : nullptr;
    d.topo = (VkPrimitiveTopology)(rng() % 11);
    d.key = key;
    return d;
}
std::vector<Program> programs() {
    std::vector<Program> out(3);
    for (int kind = 0; kind < 3; kind++) {
        Program& p = out[kind];
        p.mesh = kind == 1, p.fallback = kind == 2;
        if (p.mesh) p.stages = {{VK_SHADER_STAGE_TASK_BIT_EXT}, {VK_SHADER_STAGE_MESH_BIT_EXT}};
        else {
            if (p.fallback) p.stages = {{VK_SHADER_STAGE_COMPUTE_BIT}};
            p.stages.push_back({VK_SHADER_STAGE_VERTEX_BIT});
            p.stages.back().info.loads.mask = 0xFFFF;
        }
        p.stages.push_back({VK_SHADER_STAGE_FRAGMENT_BIT});
        for (int i = 0; i < 8; i++) p.stages.back().info.stores_frag_color[i] = true, p.stages.back().info.frag_color_components[i] = 0xF;
    }
    return out;
}
/// Everything a pipeline of this state is made from and found by, on every kind of device
std::vector<uint64_t> pipelines_of(const NvnState& s, const Targets& at, VkPrimitiveTopology topo) {
    static const std::vector<Program> all = programs();
    seen.clear();
    for (int eds3 = 0; eds3 < 16; eds3++) {
        dev.eds3_blend = eds3 & 1, dev.eds3_polygon = eds3 & 2, dev.eds3_clamp = eds3 & 4, dev.eds3_a2c = eds3 & 8;
        for (const Program& p : all) {
            put(pipeline_key(p, s, at, topo));
            for (int part = -1; part < 4; part++)
                if (!build_graphics(p, s, at, topo, part, nullptr)) put(~0ull);
        }
    }
    return seen;
}
bool same(const Draw& d, const PipeNote& n) {
    const Targets at = note_targets(n);
    return n.key == d.key && n.prog == 1 && n.variant == 2 &&
           pipelines_of(*d.s, d.at, d.topo) == pipelines_of(n.s, at, (VkPrimitiveTopology)n.topo);
}
void write_whole(const std::vector<Draw>& draws, uint64_t stamp, size_t cut) {
    FILE* f = fopen(notes_path.c_str(), "wb");
    const uint64_t head[2] = {stamp, sizeof(WholeNote)};
    fwrite(head, 8, 2, f);
    for (const Draw& d : draws) {
        auto n = std::make_unique<WholeNote>();
        n->key = d.key, n->prog = 1, n->variant = 2, n->topo = d.topo, n->n = (uint32_t)d.at.n, n->samples = d.at.samples;
        n->depth_format = d.at.depth_format, n->has_depth = d.at.depth != nullptr;
        for (int i = 0; i < 8; i++) n->color_format[i] = d.at.color_format[i];
        std::memcpy((void*)&n->s, d.s.get(), sizeof(NvnState));
        fwrite(n.get(), sizeof(WholeNote), 1, f);
    }
    for (size_t i = 0; i < cut; i++) fputc(0x5A, f);   // (a record a game that ended left cut short)
    fclose(f);
}
int main(int argc, char** argv) {
    if (argc != 3) return 2;
    notes_path = argv[1];
    static_assert(sizeof(WholeNote) == 27144, "a note of an earlier build");
    static_assert(sizeof(PipeNote) == 360);
    const int64_t start = 16;
    if (!strcmp(argv[2], "other")) {   // (another translator's notes: not this build's to read, and not touched)
        std::vector<Draw> one;
        one.push_back(random_draw(7));
        write_whole(one, program_cache_stamp() + 1, 0);
        check(pipe_notes_read().empty() && pipe_notes_refs().empty(), "notes of another translator are read");
        check(std::filesystem::file_size(notes_path) == 16 + sizeof(WholeNote), "notes of another translator are written over");
        return failures != 0;
    }
    // the notes of an earlier build, carried over
    std::vector<Draw> draws;
    for (uint64_t k = 1; k <= 60; k++) draws.push_back(random_draw(k));
    write_whole(draws, program_cache_stamp(), 1000);
    auto notes = pipe_notes_read();
    check(notes.size() == draws.size(), "a note of an earlier build is lost");
    for (size_t i = 0; i < notes.size() && i < draws.size(); i++)
        check(same(draws[i], *notes[i]), "a carried note makes another pipeline than the state it was made from");
    check(std::filesystem::file_size(notes_path) == start + draws.size() * sizeof(PipeNote), "the carried file's size");
    check(!std::filesystem::exists(notes_path + ".new"), "the file written beside it is left");
    // new ones, noted by play after them, and one it has already
    Program p;
    for (uint64_t k = 61; k <= 120; k++) {
        draws.push_back(random_draw(k));
        const Draw& d = draws.back();
        check(pipeline_note(k, p, *d.s, d.at, d.topo), "a new pipeline is not noted");
    }
    check(!pipeline_note(3, p, *draws[2].s, draws[2].at, draws[2].topo), "a carried note is noted again");
    fclose(note_file);
    notes = pipe_notes_read();
    const auto refs = pipe_notes_refs();
    check(notes.size() == draws.size() && refs.size() == draws.size(), "a note is lost");
    FILE* f = fopen(notes_path.c_str(), "rb");
    for (size_t i = 0; i < notes.size() && i < refs.size() && i < draws.size(); i++) {
        check(same(draws[i], *notes[i]), "a note read back makes another pipeline than the state it was made from");
        PipeNote at{};
        check(refs[i].key == draws[i].key && refs[i].prog == 1 && refs[i].variant == 2 &&
              !std::memcmp(refs[i].vattr, draws[i].s->vattr, sizeof refs[i].vattr), "a note's reference");
        check(pipe_note_at(f, refs[i].at, &at) && same(draws[i], at), "a note read by its place");
    }
    fclose(f);
    // (the comparison sees each value a note holds: one changed is another pipeline)
    Draw d = random_draw(1);
    d.at.n = 8, d.s->nvattr = 8, d.s->color.blend_en = 0xFF;
    for (int i = 0; i < 8; i++) d.at.color_format[i] = (VkFormat)37;
    for (int i = 0; i < 16; i++) d.s->vattr[i] = (uint32_t)i << 27 | (i % 2 ? 0x41 : 0x42);
    const NoteState whole = *d.s;
    const auto expected = pipelines_of(whole, d.at, d.topo);
    const auto changed = [&](const char* what, auto change) {
        NoteState s = whole;
        change(s);
        check(pipelines_of(s, d.at, d.topo) != expected, what);
    };
    changed("blend is not seen", [](NoteState& s) { s.blend[3] ^= 8; });
    changed("vattr is not seen", [](NoteState& s) { s.vattr[2] ^= 1; });
    changed("a stream's stride is not seen", [](NoteState& s) { s.vstream[3].stride ^= 4; });
    changed("a stream's divisor is not seen", [](NoteState& s) { s.vstream[3].divisor += 1; });
    changed("nvattr is not seen", [](NoteState& s) { s.nvattr--; });
    changed("blend_en is not seen", [](NoteState& s) { s.blend_en ^= 2; });
    changed("chmask is not seen", [](NoteState& s) { s.chmask ^= 1; });
    changed("poly_mode is not seen", [](NoteState& s) { s.poly_mode = s.poly_mode == 0 ? 1 : 0; });
    changed("depth_clamp is not seen", [](NoteState& s) { s.depth_clamp ^= 1; });
    changed("a2c is not seen", [](NoteState& s) { s.a2c ^= 1; });
    if (!failures) std::printf("pipeline notes: %zu random states make the same pipelines from both forms\n", draws.size());
    return failures != 0;
}
"""


def block(text, marker):
    start = text.index(marker)
    end = text.index("{", start) + 1
    depth = 1
    while depth:
        depth += (text[end] == "{") - (text[end] == "}")
        end += 1
    return text[start:end]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default="g++")
    parser.add_argument("--headers", type=Path, required=True)
    args = parser.parse_args()
    draw = (ROOT / "gpu/vk/vk_draw.cpp").read_text(encoding="utf-8")
    header = (ROOT / "gpu/vk/vk_draw.h").read_text(encoding="utf-8")
    parts = [HEAD, block(draw, "struct Targets {") + ";", block(header, "struct NoteState {") + ";",
             block(header, "struct PipeNote {") + ";",
             "void state_record(const Program&, const NvnState&, const Targets&, VkPrimitiveTopology, const uint8_t*) {}\n"
             "void note_color_types(const PipeNote&, uint8_t*) {}"]
    for marker in ("bool targets_ok(", "const Shader::Info* vertex_info(", "uint32_t target_write_mask(",
                   "uint64_t mix(", "int topology_class(",
                   "uint64_t pipeline_key(const Program& p, const NvnState& s, const Targets& at, VkPrimitiveTopology topo) {",
                   "VkPipeline build_graphics(const Program& p, const NvnState& s, const Targets& at, VkPrimitiveTopology topo, int part, bool* cold) {",
                   "bool note_sane(", "void pipe_notes_carry_over() {", "std::vector<std::unique_ptr<PipeNote>> pipe_notes_read() {",
                   "Targets note_targets(const PipeNote& n) {", "void drop_cut_record(", "void notes_open_locked(", "bool pipeline_note(uint64_t key",
                   "std::vector<NoteRef> pipe_notes_refs() {", "bool pipe_note_at("):
        if marker != "void drop_cut_record(" or marker in draw:   # (notes_open_locked's, where it has it)
            parts.append(block(draw, marker))
    with tempfile.TemporaryDirectory(prefix="timeLink-note-state-") as temp:
        cpp, exe = Path(temp) / "notes.cpp", Path(temp) / "notes.exe"
        cpp.write_text("\n".join(parts) + MAIN, encoding="utf-8")
        subprocess.run([args.cxx, "-std=c++20", "-O1", "-Wall", "-Wno-narrowing", "-I", str(args.headers), "-I", str(ROOT / "gpu/vk"),
                        str(cpp), "-o", str(exe)], check=True)
        for mode in ("earlier", "other"):
            subprocess.run([str(exe), str(Path(temp) / (mode + ".bin")), mode], check=True)


if __name__ == "__main__":
    main()
