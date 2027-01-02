// Real prepare(), fake NGX: observe the creation parameters and returned input range.
#include <algorithm>
#include <atomic>
#include <cassert>
#include <chrono>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <functional>
#include "dlss_checks.h"
#include "upscaler_rows.h"
namespace dlss_checks = mkwvk::dlss_checks;
namespace upscaler_rows = mkwvk::upscaler_rows;

using VkCommandBuffer = int;
enum NVSDK_NGX_PerfQuality_Value {
    NVSDK_NGX_PerfQuality_Value_MaxPerf, NVSDK_NGX_PerfQuality_Value_Balanced,
    NVSDK_NGX_PerfQuality_Value_MaxQuality, NVSDK_NGX_PerfQuality_Value_UltraPerformance,
    NVSDK_NGX_PerfQuality_Value_DLAA = 5
};
constexpr int NVSDK_NGX_DLSS_Hint_Render_Preset_K = 11, NVSDK_NGX_DLSS_Hint_Render_Preset_L = 12,
              NVSDK_NGX_DLSS_Hint_Render_Preset_M = 13, NVSDK_NGX_DLSS_Hint_Render_Preset_Default = 0;
constexpr int NVSDK_NGX_DLSS_Feature_Flags_MVLowRes = 1, NVSDK_NGX_DLSS_Feature_Flags_IsHDR = 2,
              NVSDK_NGX_DLSS_Feature_Flags_AutoExposure = 4;
constexpr const char* NVSDK_NGX_Parameter_DLSS_Hint_Render_Preset_DLAA = "aa";
constexpr const char* NVSDK_NGX_Parameter_DLSS_Hint_Render_Preset_Quality = "quality";
constexpr const char* NVSDK_NGX_Parameter_DLSS_Hint_Render_Preset_Balanced = "balanced";
constexpr const char* NVSDK_NGX_Parameter_DLSS_Hint_Render_Preset_Performance = "performance";
constexpr const char* NVSDK_NGX_Parameter_DLSS_Hint_Render_Preset_UltraPerformance = "ultra";
constexpr const char* NVSDK_NGX_Parameter_DLSS_Hint_Render_Preset_UltraQuality = "ultra-quality";
struct NVSDK_NGX_Handle {};
using NVSDK_NGX_Result = unsigned;
#define NVSDK_NGX_FAILED(result) ((result) != 0)
// (NGX's result for a creation refused for want of video memory: the one failure prepare may retry by time. Its real value
// is NVSDK_NGX_Result_Fail | 13; the stand-in only has to be this fixture's distinct failure)
constexpr NVSDK_NGX_Result NVSDK_NGX_Result_FAIL_OutOfGPUMemory = 13;
struct NVSDK_NGX_DLSS_Create_Params {
    struct {
        unsigned InWidth = 0, InHeight = 0, InTargetWidth = 0, InTargetHeight = 0;
        NVSDK_NGX_PerfQuality_Value InPerfQualityValue{};
    } Feature;
    unsigned InFeatureCreateFlags = 0;
};
struct State {
    dlss_checks::PresetSettle settle;
    unsigned feature_size = 0;
    dlss_checks::PresetSettle size_settle;
    unsigned full_frames_held = 0;
    NVSDK_NGX_Handle* feature = nullptr;
    unsigned feature_ow = 0, feature_oh = 0, feature_rw = 0, feature_rh = 0, min_rw = 0, min_rh = 0;
    unsigned feature_preset = 0;
    bool feature_hdr = false, feature_aa = false;
    uint64_t features_made = 0;
    dlss_checks::retry::Refusal refusal;
    void* caps = nullptr;
    void* params = nullptr;
};
State state;
State& st() { return state; }
std::atomic<bool> present_native_pq{false};
bool prewarm = true;   // (RX_VK_DLSS_PREWARM, on by default)
bool temporal_prewarm_on() { return prewarm; }
uint64_t frame = 0;
uint64_t texture_frame_no() { return frame; }
unsigned preset = 11;
unsigned wanted_preset() { return preset; }
int share = 0;   // (resolution_scale(): 0 is Auto)
// (vk_menu.cpp upscale_input_largest: a fixed step's size, 0x0 for the game's own dynamic size, the output's at full scale)
void upscale_input_largest(unsigned ow, unsigned oh, bool full, unsigned& w, unsigned& h) {
    const int scale = full ? 10000 : share;
    w = ow, h = oh;
    if (scale <= 0) w = h = 0;
    else if (scale < 10000) upscaler_rows::share_size(ow, oh, scale, w, h);
}
void logf(const char*, ...) {}
void note_work() {}   // (NGX's own commands, counted as work)
void temporal_later(std::function<void()> f) { f(); }
void NVSDK_NGX_VULKAN_ReleaseFeature(NVSDK_NGX_Handle*) {}
void NVSDK_NGX_Parameter_SetUI(void*, const char*, unsigned) {}
namespace mkwvk::rec { enum { B_DIRECT }; void boundary(int) {} }
struct Settings { unsigned w, h, min_w, min_h, max_w, max_h; bool fails = false; };
Settings settings[6];
unsigned queries = 0, creations = 0;
NVSDK_NGX_Result create_result = 0;   // (0: made; else the result NGX's creation returns)
NVSDK_NGX_DLSS_Create_Params captured;
NVSDK_NGX_Result NGX_DLSS_GET_OPTIMAL_SETTINGS(void*, unsigned, unsigned, NVSDK_NGX_PerfQuality_Value mode,
    unsigned* w, unsigned* h, unsigned* max_w, unsigned* max_h, unsigned* min_w, unsigned* min_h, float*) {
    queries++;
    const auto& s = settings[mode];
    *w = s.w; *h = s.h; *max_w = s.max_w; *max_h = s.max_h; *min_w = s.min_w; *min_h = s.min_h;
    return s.fails ? 1 : 0;
}
NVSDK_NGX_Result NGX_VULKAN_CREATE_DLSS_EXT(int, int, int, NVSDK_NGX_Handle** handle, void*,
                                         NVSDK_NGX_DLSS_Create_Params* params) {
    static NVSDK_NGX_Handle feature;
    captured = *params;
    creations++;
    *handle = create_result ? nullptr : &feature;
    return create_result;
}
const char* test_getenv(const char*) { return nullptr; }
#define getenv test_getenv
/* PREPARE */
#undef getenv
/* RELEASE */
/* RETRY */

void reset() {
    state = {}; frame = 0; queries = creations = 0; create_result = 0; prewarm = true; share = 0;
    settings[2] = {2293, 960, 1720, 720, 3440, 1440};
    settings[5] = {3440, 1440, 3440, 1440, 3440, 1440};
    settings[1] = {2007, 840, 1720, 720, 3440, 1440};
    settings[0] = {1720, 720, 1720, 720, 3440, 1440};
    settings[3] = {1146, 480, 1146, 480, 1146, 480};
}
int call(unsigned rw, unsigned rh, unsigned& iw, unsigned& ih, bool native = false) {
    const char* why = nullptr;
    return prepare(0, rw, rh, 3440, 1440, native, &iw, &ih, &why);
}
int main() {
    for (unsigned p : {11u, 12u, 13u}) for (bool hdr : {false, true}) {
        reset(); preset = p; present_native_pq = hdr;
        unsigned iw = 0, ih = 0;
        assert(call(2294, 960, iw, ih) == 2);
        assert(captured.Feature.InWidth == 2293 && captured.Feature.InHeight == 960);
        assert(captured.Feature.InTargetWidth == 3440 && captured.Feature.InTargetHeight == 1440);
        assert(captured.Feature.InPerfQualityValue == NVSDK_NGX_PerfQuality_Value_MaxQuality);
        assert(captured.InFeatureCreateFlags == unsigned(1 | (hdr ? 6 : 0)));
        assert(state.feature_preset == p && iw == 3440 && ih == 1440);
        const unsigned before = queries;
        // The full advertised dynamic range remains available without recreating.
        assert(call(2867, 1200, iw, ih) == 1 && creations == 1 && queries == before);
        assert(call(1720, 720, iw, ih) == 1 && creations == 1);
        assert(call(1434, 600, iw, ih) == 0 && creations == 1 && state.feature != nullptr);
        // Native AA retains the full-resolution creation size.
        assert(call(3440, 1440, iw, ih, true) == 2 && creations == 2);
        assert(captured.Feature.InWidth == 3440 && captured.Feature.InHeight == 1440);
        assert(captured.Feature.InPerfQualityValue == NVSDK_NGX_PerfQuality_Value_DLAA);
        assert(iw == 3440 && ih == 1440);
    }
    for (bool on : {true, false}) {
        // DLSS (not native AA) at a full-size frame: with RX_VK_DLSS_PREWARM the scaled mode whose range holds it, else DLAA's.
        reset(); prewarm = on;
        unsigned iw = 0, ih = 0;
        assert(call(3440, 1440, iw, ih) == 2);
        assert(captured.Feature.InPerfQualityValue ==
               (on ? NVSDK_NGX_PerfQuality_Value_MaxQuality : NVSDK_NGX_PerfQuality_Value_DLAA));
        assert(state.feature_aa == !on);
    }
    reset(); preset = 11;
    settings[2].fails = true;  // Skipped entries must not shift the selected optimal dimensions.
    unsigned iw = 0, ih = 0;
    assert(call(2294, 960, iw, ih) == 2);
    assert(captured.Feature.InWidth == 2007 && captured.Feature.InHeight == 840);
    assert(captured.Feature.InPerfQualityValue == NVSDK_NGX_PerfQuality_Value_Balanced);
    reset();
    assert(call(1147, 480, iw, ih) == 2);
    assert(captured.Feature.InWidth == 1146 && captured.Feature.InHeight == 480);
    assert(iw == 1147 && ih == 480);  // Rounded render size still receives sufficient backing storage.
    // (a failure that is not out of video memory stays refused: not tried again each frame, nor after a retry interval,
    // only at once for another key)
    reset(); create_result = 1;
    assert(call(2294, 960, iw, ih) == 0 && creations == 1);
    assert(call(2294, 960, iw, ih) == 0 && creations == 1);
    frame = 100000;
    assert(call(2294, 960, iw, ih) == 0 && creations == 1);
    preset = 12;
    assert(call(2294, 960, iw, ih) == 0 && creations == 2);
    // (out of video memory is often temporary: tried again once the interval has passed, at most three attempts, then the
    // refusal stays. A different key is tried at once)
    reset(); preset = 11; create_result = NVSDK_NGX_Result_FAIL_OutOfGPUMemory;
    frame = 0;
    assert(call(2294, 960, iw, ih) == 0 && creations == 1);
    frame = 599;
    assert(call(2294, 960, iw, ih) == 0 && creations == 1);
    frame = 600;
    assert(call(2294, 960, iw, ih) == 0 && creations == 2);
    frame = 1199;
    assert(call(2294, 960, iw, ih) == 0 && creations == 2);
    frame = 1200;
    assert(call(2294, 960, iw, ih) == 0 && creations == 3);
    frame = 1800;
    assert(call(2294, 960, iw, ih) == 0 && creations == 3);
    frame = 100000;
    assert(call(2294, 960, iw, ih) == 0 && creations == 3);
    preset = 12;
    assert(call(2294, 960, iw, ih) == 0 && creations == 4);
    // (a final refusal is cleared by a DLSS setting change: dlss_retry clears it and the next call creates at once)
    reset(); preset = 11; create_result = NVSDK_NGX_Result_FAIL_OutOfGPUMemory;
    frame = 0;
    assert(call(2294, 960, iw, ih) == 0 && creations == 1);
    frame = 600;
    assert(call(2294, 960, iw, ih) == 0 && creations == 2);
    frame = 1200;
    assert(call(2294, 960, iw, ih) == 0 && creations == 3);
    assert(state.refusal.ended && state.refusal.tries == 3);
    dlss_retry();
    assert(state.refusal.key == 0 && state.refusal.tries == 0 && !state.refusal.ended);
    create_result = 0; frame = 1201;
    assert(call(2294, 960, iw, ih) == 2 && creations == 4);
    // (and by release(), another engine chosen or the chain idle: the feature and the refusal go together)
    reset(); preset = 11; create_result = NVSDK_NGX_Result_FAIL_OutOfGPUMemory;
    frame = 0;
    assert(call(2294, 960, iw, ih) == 0 && creations == 1);
    frame = 600;
    assert(call(2294, 960, iw, ih) == 0 && creations == 2);
    frame = 1200;
    assert(call(2294, 960, iw, ih) == 0 && creations == 3);
    static NVSDK_NGX_Handle kept;
    state.feature = &kept;
    release();
    assert(state.refusal.key == 0 && state.refusal.tries == 0 && !state.refusal.ended && state.feature == nullptr);
    create_result = 0; frame = 1201;
    assert(call(2294, 960, iw, ih) == 2 && creations == 4);
    const auto ranged = [] {
        reset(); preset = 11;
        settings[2] = {2293, 960, 1720, 720, 3440, 1440};   // (Quality)
        settings[1] = {1995, 835, 1720, 720, 3440, 1440};   // (Balanced)
        settings[0] = {1720, 720, 1720, 720, 3440, 1440};   // (Performance)
    };
    // (a fixed step's feature is made at its own size: 67 % at 2294x960, the game's twelfths. 75 % is Quality's too, but its
    // size is not 67 %'s: made again at 2580x1080 once the row has held it, and back down to 67 % made again too, though the
    // range holds it: NGX keeps the larger buffers and presets L and M cost what they hold. The game's own dynamic size
    // (Auto) names no largest size: NGX's recommended one)
    ranged(); share = 6667; frame = 0;
    assert(call(2294, 960, iw, ih) == 2 && captured.Feature.InWidth == 2294 && captured.Feature.InHeight == 960);
    share = 7500; frame = 100;
    assert(call(2580, 1080, iw, ih) == 1 && creations == 1);
    frame = 130;
    assert(call(2580, 1080, iw, ih) == 2 && creations == 2);
    assert(captured.Feature.InWidth == 2580 && captured.Feature.InHeight == 1080 &&
           captured.Feature.InPerfQualityValue == NVSDK_NGX_PerfQuality_Value_MaxQuality);
    share = 6667; frame = 200;
    assert(call(2294, 960, iw, ih) == 1 && creations == 2);
    frame = 230;
    assert(call(2294, 960, iw, ih) == 2 && creations == 3 && captured.Feature.InWidth == 2294);
    share = 0; frame = 300;
    assert(call(1720, 720, iw, ih) == 1 && creations == 3);
    frame = 330;
    assert(call(1720, 720, iw, ih) == 2 && creations == 4 && captured.Feature.InWidth == 2293);
    // (DLAA to 75 %: the first frames still come at full size. They are not given to a feature (the game's own upscale draws
    // them), at most 30 in a row; the feature is made from the first frame at 75 %, at its size)
    ranged(); share = 7500; frame = 0;
    assert(call(3440, 1440, iw, ih) == 0 && call(3440, 1440, iw, ih) == 0 && creations == 0);
    assert(call(2580, 1080, iw, ih) == 2 && creations == 1 && captured.Feature.InWidth == 2580);
    assert(call(3440, 1440, iw, ih) == 0 && creations == 1);   // (one again later: not given to the 75 % feature either)
    for (int i = 0; i < 29; i++) call(3440, 1440, iw, ih);
    assert(call(3440, 1440, iw, ih) == 1 && creations == 1);   // (the 31st in a row: the game stays at full size, taken)
    for (int i = 0; i < 40; i++) assert(call(3440, 1440, iw, ih) == 1 && creations == 1);   // (and every one after it)
    call(2580, 1080, iw, ih);
    assert(call(3440, 1440, iw, ih) == 0);   // (after a frame at its size they are held again)
    // (a fixed step's first frame at its size before the row has settled (a load right after the change): made at once, as
    // the first feature always is, at that size)
    ranged(); share = 9167; frame = 0;
    assert(call(3154, 1320, iw, ih) == 2 && captured.Feature.InWidth == 3154);
    std::puts("DLSS recommended feature sizes, dynamic ranges, native AA, failure handling pass");
}
