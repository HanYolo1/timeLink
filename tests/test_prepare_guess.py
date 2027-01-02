"""The count of pipelines the shaders' preparation starts its bar from (gpu/vk/vk_draw.cpp prepare_guess): each pipeline of the state
lists once, by their own record size, and the notes of an earlier preparation not added to the lists they came from.

It was the shipped list's bytes over version 1's record size, records and not pipelines, plus the notes: 45,213 where a preparation
built 24,726, and about 69,900 when it ran again. No game and no GPU: the functions are cut out and compiled with stubs.

python -I -B tests/test_prepare_guess.py [--cxx g++]
"""
import argparse
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

RUN_ALL_ARGS = ["--cxx", "g++"]
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "nx2"))
import pipeline_states as ps


def cut(source, start, end="\n}\n"):
    at = source.index(start)
    return source[at:source.index(end, at) + len(end)]


STUBS = r'''
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <string>
#include <unordered_set>
#include <vector>
#define _fseeki64 fseek
#define _ftelli64 ftell
enum VkPrimitiveTopology { VK_PRIMITIVE_TOPOLOGY_TRIANGLE_LIST = 3 };
int topology_class(VkPrimitiveTopology t) { return t >= 3 && t <= 5 ? 1 : 0; }
struct { bool eds3_polygon = true, eds3_clamp = true, eds3_blend = true, eds3_a2c = true; } dev;
struct PipeNote { char bytes[100]; };
std::string dir;
bool create = true, no_list = false;
std::string seed_path() { return dir + "seed"; }
std::string pipe_notes_path() { return dir + "notes"; }
std::string computes_path() { return dir + "computes"; }
std::string state_list_path(const char* name) { return dir + name; }
uint64_t program_cache_stamp() { return 77; }
void pipe_notes_carry_over() {}   // (tests/test_pipeline_note_state.py)
bool programs_load_at_create() { return create; }
bool env_on(const char*) { return no_list; }
'''

MAIN = r'''
int main(int argc, char** argv) {
    dir = argv[1];
    create = strcmp(argv[2], "start") != 0;
    if (argc > 3) dev.eds3_blend = false;
    size_t out[3];
    prepare_guess(out);
    printf("%zu %zu %zu\n", out[0], out[1], out[2]);
}
'''


def record(code, topo=3, blend=0, stride=0, poly=0, vattr=0, mesh=0, kind=0):
    r = bytearray(ps.SIZE2)
    struct.pack_into("<Q", r, 0, code)
    fields = [0] * 89
    fields[0], fields[5], fields[6], fields[7], fields[8] = code, mesh, topo, 1, 1
    fields[27], fields[35], fields[51], fields[52], fields[84], fields[86] = blend, vattr, 1, stride, 1 if blend else 0, poly
    ps._V2.pack_into(r, 0, *(fields + [0, 0] + [0] * 24 + [b""] + [kind, 0]))
    return bytes(r)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--cxx", default="g++")
    a = parser.parse_args()
    draw = (ROOT / "gpu" / "vk" / "vk_draw.cpp").read_text(encoding="utf-8")
    code = (STUBS + cut(draw, "constexpr char kStateMagic2[8]", "\n") + cut(draw, "struct StateRec2 {", "\n};\n")
            + cut(draw, "template <class R>\nuint64_t state_hash(") + cut(draw, "size_t state_list_count(")
            + cut(draw, "void prepare_guess(size_t out[3]) {") + MAIN)
    with tempfile.TemporaryDirectory(prefix="prepare-guess-") as tmp:
        tmp = Path(tmp)
        (tmp / "t.cpp").write_text(code, encoding="utf-8")
        subprocess.run([a.cxx, "-std=c++20", "-O1", "-Wall", str(tmp / "t.cpp"), "-o", str(tmp / "t")], check=True)
        case = [0]

        def guess(*args, **files):
            case[0] += 1
            d = tmp / ("case%d" % case[0])
            d.mkdir()
            for name, data in files.items():
                (d / {"shipped": "timeLink_pipeline_states_shipped.bin", "own": "timeLink_pipeline_states.bin"}.get(name, name)).write_bytes(data)
            out = subprocess.run([str(tmp / "t"), str(d) + "/", *args], check=True, capture_output=True, text=True).stdout
            return [int(x) for x in out.split()]

        def expect(what, got, want):
            if got != want:
                raise SystemExit("%s: %s, not %s" % (what, got, want))

        # (six records of three pipelines: the blend, the stride, the polygon mode and a triangle strip for a list are set at the draw)
        shipped = ps.pack([record(1), record(1, blend=5), record(1, stride=16), record(1, topo=5, poly=2), record(1, vattr=9), record(2),
                           record(900, kind=1), record(901, kind=1)])
        notes = struct.pack("<QQ", 77, 100) + bytes(100 * 3)
        expect("a first preparation", guess("create", shipped=shipped)[2], 3)
        expect("a blend that is baked in", guess("create", "baked", shipped=shipped)[2], 4)
        expect("the player's own list, a pipeline of it new", guess("create", shipped=shipped, own=ps.pack([record(2), record(3)]))[2], 4)
        expect("a mesh program's vertex layout", guess("create", shipped=ps.pack([record(1, mesh=1), record(1, mesh=1, vattr=4)]))[2], 1)
        expect("prepared before: the lists are in the notes", guess("create", shipped=shipped, notes=notes)[2], 3)
        expect("more pipelines met in play", guess("create", shipped=shipped, notes=notes + bytes(200))[2], 5)
        expect("another build's notes", guess("create", notes=struct.pack("<QQ", 76, 100) + bytes(300))[2], 0)
        expect("loads before the title: the compute programs too", guess("start", shipped=shipped, computes=b"HKCOMP1\0" + bytes(24))[2], 6)
        expect("no files", guess("create"), [0, 0, 0])
        expect("a file cut short", guess("create", shipped=shipped[:12 + ps.SIZE2 + 7], notes=b"abc")[2], 1)
        expect("the seed's programs", guess("create", seed=b"HKSEED01" + struct.pack("<II", 100, 0))[:2], [100, 150])

        # the list timeLink ships: a preparation of it on 2026-12-26 built 24,726 pipelines
        recs = ps.merged(ps.sources_dir(ROOT), strict=False)
        graphics = sum(ps.kind(r) == 0 for r in recs)
        n = guess("create", shipped=ps.pack(recs))[2]
        if not graphics * 0.4 < n < graphics * 0.75:
            raise SystemExit("the shipped list's %d records counted as %d pipelines" % (graphics, n))
        print("the shipped list: %d pipelines counted in %d records" % (n, graphics))


if __name__ == "__main__":
    main()
