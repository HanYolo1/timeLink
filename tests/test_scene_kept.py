"""What DLSS and FSR keep of a frame's scene, no game, SDK or GPU: the depth and the scene's target stay usable when other
textures go (vk_texture.cpp kept_texture_stands), and a character's whole bone palette is found and taken (vk_draw.cpp
skin_check, dlss_actor.h kMaxBones).

    python tests/test_scene_kept.py [--cxx g++]
"""
import argparse
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VK = ROOT / "gpu" / "vk"


def block(text, start, end="\n}\n"):
    at = text.index(start)
    return text[at:text.index(end, at) + len(end)]


SOURCE = r"""
#include <cstdint>
#include <cstdio>
#include <memory>
#include <unordered_map>
#include "dlss_actor.h"
using VkImage = int;
enum { VK_NULL_HANDLE = 0 };
struct Texture { uint64_t gpu; VkImage image; };
/* KEPT */
std::unordered_multimap<uint64_t, Texture*> by_gpu;
uint64_t destroy_gen = 1;
/* TEXTURES */
struct nvn_p_bind_buf { uint64_t addr; uint64_t size; };
struct NvnState { nvn_p_bind_buf ubo[1][8]; };
static uint64_t palette_of(const NvnState& s) {
    const auto found = [&]() -> const nvn_p_bind_buf* {
        const auto pick = [&](const nvn_p_bind_buf*& out) {
/* PALETTE */
            out = &bones;
        };
        const nvn_p_bind_buf* out = nullptr;
        pick(out);
        return out;
    }();
    return found ? found->addr : 0;
}
static int failures = 0;
static void expect(bool ok, const char* what) { if (!ok) failures++, std::printf("FAIL: %s\n", what); }
int main() {
    auto depth = std::make_unique<Texture>(Texture{0x1000, 7});
    Texture other{0x1000, 8};
    by_gpu.emplace(0x1000, &other), by_gpu.emplace(0x1000, depth.get());
    const KeptTexture k = keep_texture(depth.get());
    expect(kept_texture_stands(k, depth.get()), "nothing went: the depth stands");
    destroy_gen++;
    expect(kept_texture_stands(k, depth.get()), "another texture went: the depth still stands");
    depth->image = 9;
    expect(!kept_texture_stands(k, depth.get()), "its image was moved: not used");
    Texture* gone = depth.get();
    by_gpu.clear(), depth.reset();
    expect(!kept_texture_stands(k, gone), "the depth itself went: not used, and not read");
    expect(!kept_texture_stands(keep_texture(nullptr), nullptr), "no depth: none stands");

    NvnState s{};
    s.ubo[0][3] = {0x30, 281 * 48}, s.ubo[0][4] = {0x40, 96};
    expect(palette_of(s) == 0x30, "the palette in binding 3 comes first");
    s.ubo[0][3] = {0x30, 64};
    expect(palette_of(s) == 0x40, "the wind's block in binding 3: the palette in binding 4");
    s.ubo[0][4] = {0x40, 100};
    expect(palette_of(s) == 0, "a palette in neither: no actor motion");
    expect(dlss_actor::kMaxBones >= 281, "Link's whole palette is taken");
    if (failures) return 1;
    std::printf("scene kept: ok\n");
}
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cxx", default="g++")
    args = parser.parse_args()
    texture = (VK / "vk_texture.cpp").read_text(encoding="utf-8")
    header = (VK / "vk_texture.h").read_text(encoding="utf-8")
    draw = (VK / "vk_draw.cpp").read_text(encoding="utf-8")
    temporal = (VK / "vk_temporal.cpp").read_text(encoding="utf-8")
    palette = block(draw, "    const auto palette = [](const nvn_p_bind_buf& b)", "if (!palette(bones)) return;\n")
    source = (SOURCE.replace("/* KEPT */", block(header, "struct KeptTexture {", "};\n"))
              .replace("/* TEXTURES */", "\n".join(block(texture, name) for name in
                       ("bool texture_alive(", "KeptTexture keep_texture(", "bool kept_texture_stands(")))
              .replace("/* PALETTE */", palette))
    if "k.bones_size / 48, dlss_actor::kMaxBones)" not in temporal:
        raise SystemExit("FAIL: temporal_note_skinned_draw does not take kMaxBones of the palette")
    for name, kept in (("vk_temporal.cpp", 2), ("vk_fsr3_inputs.cpp", 1), ("vk_reactive.cpp", 1)):
        text = (VK / name).read_text(encoding="utf-8")
        if text.count("kept_texture_stands(") != kept:
            raise SystemExit("FAIL: %s does not ask for its own kept texture alone" % name)
    with tempfile.TemporaryDirectory(prefix="scene-kept-") as tmp:
        cpp, exe = Path(tmp) / "test.cpp", Path(tmp) / "test.exe"
        cpp.write_text(source, encoding="utf-8")
        subprocess.run([args.cxx, "-std=c++20", "-O1", "-Wall", "-I", str(VK), "-o", str(exe), str(cpp)], check=True)
        raise SystemExit(subprocess.run([str(exe)]).returncode)


if __name__ == "__main__":
    main()
