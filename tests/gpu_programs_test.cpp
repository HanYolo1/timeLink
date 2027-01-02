#include <cstdio>
#include "../gpu/vk/gpu_programs.h"
using namespace gpu_programs;
static int failed;
#define CHECK(x) do { if (!(x)) std::printf("FAIL line %d: %s\n", __LINE__, #x), failed++; } while (0)
int main() {
    CHECK(who_is("DWM.exe") == kDesktop && who_is("sunshine.exe") == kStreaming && who_is("sunshine_wgc_capture.exe") == kStreaming);
    CHECK(who_is("browser.exe") == kOthers && who_is("") == kOthers);
    const std::string a = "_luid_0x00000000_0x0000D1B2_phys_0_eng_", b = "_luid_0x00000000_0x0000AAAA_phys_0_eng_";
    const std::map<uint32_t, std::string> names{{10, "the_game.exe"}, {20, "dwm.exe"}, {30, "sunshine.exe"}, {40, "secret.exe"}};
    const std::vector<Counter> c{
        {"pid_10" + a + "0_engtype_3D", 60}, {"pid_10" + a + "5_engtype_Compute_0", 2}, {"pid_10" + b + "0_engtype_3D", 1},
        {"pid_20" + a + "0_engtype_3D", 5},  {"pid_20" + b + "0_engtype_3D", 50},       {"pid_30" + a + "0_engtype_3D", 12},
        {"pid_30" + a + "1_engtype_3D", 1},  {"pid_30" + a + "8_engtype_VideoEncode", 25}, {"pid_30" + a + "9_engtype_VideoDecode", 9},
        {"pid_40" + a + "3_engtype_Copy", 3}, {"pid_50" + a + "0_engtype_3D", 4},       {"_Total", 99}};
    const Use u = add_up(c, 10, names);
    CHECK(u.found && u.percent[kSelf][k3D] == 60 && u.percent[kSelf][kCompute] == 2);   // (the other card's are left out)
    CHECK(u.percent[kDesktop][k3D] == 5);
    CHECK(u.percent[kStreaming][k3D] == 13 && u.percent[kStreaming][kEncode] == 25);
    CHECK(u.percent[kOthers][k3D] == 4 && u.percent[kOthers][kCopy] == 3);
    CHECK(line(u).find("secret") == std::string::npos);
    CHECK(line(u).find("a streaming host 13.0/0.0/0.0/25.0") != std::string::npos);
    CHECK(!add_up(c, 99, names).found && !add_up({}, 10, names).found);
    if (!failed) std::printf("ok: the GPU's work by program\n");
    return failed != 0;
}
