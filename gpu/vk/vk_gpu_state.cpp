// (timelink) The NVIDIA card's state in the log beside the GPU's times (every 600 presents): its clocks, how busy it and its video
// encoder are, and why its clocks are held back. A frame's GPU time says nothing of those: the same scene takes half as long again
// at a laptop's or an idle desktop's clocks, or while a streaming host encodes the picture. Through NVML, which NVIDIA's driver
// installs (nvml.dll in System32): asked on a worker thread, only reads, nothing without it. RX_VK_GPU_STATE=0: not asked
#include "vk_internal.h"

#include <atomic>
#include <cstdlib>
#include <cstring>
#include <string>
#ifdef _WIN32
#include <windows.h>
#endif

#include "vk_jobs.h"

namespace mkwvk {

#ifdef _WIN32
namespace {
// (NVML's C interface, as its documentation has it: a return of 0 is success, a device is an opaque pointer)
using Device = struct NvmlDevice*;
struct Utilization { unsigned gpu, memory; };
struct Nvml {
    int (*init)() = nullptr;
    int (*count)(unsigned*) = nullptr;
    int (*by_index)(unsigned, Device*) = nullptr;
    int (*name)(Device, char*, unsigned) = nullptr;
    int (*clock)(Device, int, unsigned*) = nullptr;
    int (*max_clock)(Device, int, unsigned*) = nullptr;
    int (*utilization)(Device, Utilization*) = nullptr;
    int (*encoder)(Device, unsigned*, unsigned*) = nullptr;
    int (*reasons)(Device, unsigned long long*) = nullptr;
    Device device = nullptr;
};
/// The card the renderer runs on, by its name; no device when NVML or the card is not there
Nvml open() {
    Nvml n;
    const HMODULE m = LoadLibraryExA("nvml.dll", nullptr, LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!m) return n;
    const auto get = [&](auto& f, const char* name) {
        f = reinterpret_cast<std::remove_reference_t<decltype(f)>>(reinterpret_cast<void*>(GetProcAddress(m, name)));
        return f != nullptr;
    };
    if (!get(n.init, "nvmlInit_v2") || !get(n.count, "nvmlDeviceGetCount_v2") || !get(n.by_index, "nvmlDeviceGetHandleByIndex_v2") ||
        !get(n.name, "nvmlDeviceGetName") || !get(n.clock, "nvmlDeviceGetClockInfo") || n.init() != 0)
        return n;
    get(n.max_clock, "nvmlDeviceGetMaxClockInfo"), get(n.utilization, "nvmlDeviceGetUtilizationRates");
    get(n.encoder, "nvmlDeviceGetEncoderUtilization"), get(n.reasons, "nvmlDeviceGetCurrentClocksThrottleReasons");
    unsigned count = 0;
    if (n.count(&count) != 0) return n;
    for (unsigned i = 0; i < count && !n.device; i++) {
        Device d = nullptr;
        char name[96] = {};
        if (n.by_index(i, &d) == 0 && n.name(d, name, sizeof name) == 0 && !strcmp(name, dev.props.deviceName)) n.device = d;
    }
    return n;
}
void ask() {
    static const Nvml n = open();   // (one worker at a time: gpu_state_log)
    if (!n.device) return;
    constexpr int kGraphics = 0, kMemory = 2;
    unsigned core = 0, core_max = 0, memory = 0, encoder = 0, period = 0;
    unsigned long long why = 0;
    Utilization u{};
    if (n.clock(n.device, kGraphics, &core) != 0 || n.clock(n.device, kMemory, &memory) != 0) return;
    if (n.max_clock) n.max_clock(n.device, kGraphics, &core_max);
    if (n.utilization) n.utilization(n.device, &u);
    if (n.encoder) n.encoder(n.device, &encoder, &period);
    if (n.reasons) n.reasons(n.device, &why);
    std::string held;
    const struct { unsigned long long bit; const char* what; } kinds[] = {
        {0x1, "idle"}, {0x2, "a clock set by an application"}, {0x4, "power limit"}, {0x8 | 0x40 | 0x80, "hardware slowdown"},
        {0x20, "temperature"}, {0x100, "a display's clock"}};
    for (const auto& k : kinds)
        if (why & k.bit) held += (held.empty() ? "" : ", ") + std::string(k.what);
    logf("vk: the GPU now: %u MHz of %u, memory %u MHz; busy %u%%, its video encoder %u%% (every program's work); clocks held by: %s", core,
         core_max, memory, u.gpu, encoder, held.empty() ? "nothing" : held.c_str());
}
}   // namespace
#endif

void gpu_state_log() {
#ifdef _WIN32
    static const bool on = dev.props.vendorID == 0x10DE && !(getenv("RX_VK_GPU_STATE") && !atoi(getenv("RX_VK_GPU_STATE")));
    static std::atomic<bool> busy{false};
    if (!on || busy.exchange(true)) return;
    jobs_push([] {
        ask();
        busy = false;
    });
#endif
}

}   // namespace mkwvk
