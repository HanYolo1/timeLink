// (timelink) The NVIDIA card's state in the log beside the GPU's times (every 600 presents): its clocks, how busy it and its video
// encoder are, and why its clocks are held back. A frame's GPU time says nothing of those: the same scene takes half as long again
// at a laptop's or an idle desktop's clocks, or while a streaming host encodes the picture. Through NVML, which NVIDIA's driver
// installs (nvml.dll in System32): asked on a worker thread, only reads, nothing without it. And whose work it does, this program's,
// Windows' desktop's or a streaming host's, from Windows' own counters, on any card (gpu_programs.h). RX_VK_GPU_STATE=0: not asked
#include "vk_internal.h"

#include <atomic>
#include <cstdlib>
#include <cstring>
#include <map>
#include <string>
#include <utility>
#include <vector>
#ifdef _WIN32
#include <windows.h>
#include <pdh.h>
#include <pdhmsg.h>
#include <tlhelp32.h>
#endif

#include "gpu_programs.h"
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
/// pdh.dll's functions, and one query of every program's GPU engines kept open: each ask gives the time since the one before
struct Counters {
    decltype(&PdhCollectQueryData) collect = nullptr;
    decltype(&PdhGetFormattedCounterArrayA) values = nullptr;
    PDH_HQUERY query = nullptr;
    PDH_HCOUNTER counter = nullptr;
    bool ok = false;
};
Counters open_counters() {
    Counters c;
    const HMODULE m = LoadLibraryExA("pdh.dll", nullptr, LOAD_LIBRARY_SEARCH_SYSTEM32);
    if (!m) return c;
    const auto get = [&](auto& f, const char* name) {
        f = reinterpret_cast<std::remove_reference_t<decltype(f)>>(reinterpret_cast<void*>(GetProcAddress(m, name)));
        return f != nullptr;
    };
    decltype(&PdhOpenQueryA) open_query = nullptr;
    decltype(&PdhAddEnglishCounterA) add = nullptr;   // (the English name: Windows' own language does not matter)
    c.ok = get(open_query, "PdhOpenQueryA") && get(add, "PdhAddEnglishCounterA") && get(c.collect, "PdhCollectQueryData") &&
           get(c.values, "PdhGetFormattedCounterArrayA") && open_query(nullptr, 0, &c.query) == ERROR_SUCCESS &&
           add(c.query, "\\GPU Engine(*)\\Utilization Percentage", 0, &c.counter) == ERROR_SUCCESS;
    return c;
}
void ask_programs() {
    static const Counters c = open_counters();   // (one worker at a time: gpu_state_log)
    static bool first = true;
    if (!c.ok || c.collect(c.query) != ERROR_SUCCESS || std::exchange(first, false)) return;
    DWORD bytes = 0, count = 0;
    constexpr DWORD kFormat = PDH_FMT_DOUBLE | PDH_FMT_NOCAP100;
    if (c.values(c.counter, kFormat, &bytes, &count, nullptr) != (PDH_STATUS)PDH_MORE_DATA || !bytes) return;
    std::vector<PDH_FMT_COUNTERVALUE_ITEM_A> items(bytes / sizeof(PDH_FMT_COUNTERVALUE_ITEM_A) + 1);   // (the names lie behind them)
    bytes = (DWORD)(items.size() * sizeof items[0]);
    if (c.values(c.counter, kFormat, &bytes, &count, items.data()) != ERROR_SUCCESS) return;
    std::vector<gpu_programs::Counter> counters;
    for (DWORD i = 0; i < count; i++)
        if (items[i].szName && (items[i].FmtValue.CStatus == PDH_CSTATUS_VALID_DATA || items[i].FmtValue.CStatus == PDH_CSTATUS_NEW_DATA))
            counters.push_back({items[i].szName, items[i].FmtValue.doubleValue});
    std::map<uint32_t, std::string> names;   // (from a snapshot: a service's own process would not let its name be asked)
    const HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (snap != INVALID_HANDLE_VALUE) {
        PROCESSENTRY32 p{};
        p.dwSize = sizeof p;
        for (BOOL more = Process32First(snap, &p); more; more = Process32Next(snap, &p)) names[p.th32ProcessID] = p.szExeFile;
        CloseHandle(snap);
    }
    const gpu_programs::Use u = gpu_programs::add_up(counters, GetCurrentProcessId(), names);
    if (u.found)
        logf("vk: the GPU's work by program since the last such line (%% of the time: 3D/compute/copy/video encoder): %s",
             gpu_programs::line(u).c_str());
}
/// Windows' commit limit, RAM and the page file together, and how much of it all programs hold: near it the texture cache shrinks
/// (RX_VK_COMMIT_RESERVE_MB), and a small page file looks like a memory leak
void commit_log() {
    MEMORYSTATUSEX m{};
    m.dwLength = sizeof m;
    if (!GlobalMemoryStatusEx(&m)) return;
    const auto mb = [](uint64_t b) { return (unsigned long long)(b >> 20); };
    logf("vk: Windows' commit: %llu of %llu MB in use by every program (%llu MB of RAM, a page file of %llu MB)",
         mb(m.ullTotalPageFile - m.ullAvailPageFile), mb(m.ullTotalPageFile), mb(m.ullTotalPhys),
         mb(m.ullTotalPageFile > m.ullTotalPhys ? m.ullTotalPageFile - m.ullTotalPhys : 0));
}
}   // namespace
#endif

void gpu_state_log() {
#ifdef _WIN32
    static const bool on = !(getenv("RX_VK_GPU_STATE") && !atoi(getenv("RX_VK_GPU_STATE")));
    static std::atomic<bool> busy{false};
    if (!on || busy.exchange(true)) return;
    jobs_push([] {
        if (dev.props.vendorID == 0x10DE) ask();
        ask_programs();
        commit_log();
        busy = false;
    });
#endif
}

}   // namespace mkwvk
