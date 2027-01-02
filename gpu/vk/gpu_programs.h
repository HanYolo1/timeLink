// (timelink) Whose work the GPU does, from the names Windows gives its per-program GPU counters (vk_gpu_state.cpp, one log line
// every 600 presents), apart from Windows so that tests/gpu_programs_test.cpp can run it.
//
// The time between the game's recordings (gpu_split.h) is the GPU's share for everything else: an RTX 5070 Ti at 4K had ~3 ms of it
// a picture, with the card busy all the while. NVML says how busy the card is, not with whose work.
//
// Programs are told apart only as this one, Windows' desktop (dwm.exe), a streaming host and the rest: no other program's name
// goes into a log that players share.
#pragma once

#include <array>
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <map>
#include <string>
#include <vector>

namespace gpu_programs {

enum Who { kSelf, kDesktop, kStreaming, kOthers, kWhos };
enum Engine { k3D, kCompute, kCopy, kEncode, kEngines };   // (an engine of another type is left out)

/// One counter: "pid_1234_luid_0x00000000_0x0000D1B2_phys_0_eng_0_engtype_3D", and how busy it was in percent
struct Counter {
    std::string instance;
    double percent = 0;
};

struct Use {
    double percent[kWhos][kEngines] = {};
    bool found = false;   // (this program's card is known)
};

/// Whose program a file name is ("dwm.exe"): the names of Windows' compositor and of the game streaming hosts
inline Who who_is(const std::string& exe) {
    std::string n;
    for (char c : exe) n += c >= 'A' && c <= 'Z' ? (char)(c + 32) : c;
    if (n == "dwm.exe") return kDesktop;
    for (const char* host : {"sunshine", "apollo", "vibepollo", "vibeshine"})
        if (!n.rfind(host, 0)) return kStreaming;
    return kOthers;
}

inline bool parse(const std::string& s, uint32_t& pid, std::string& card, Engine& engine) {
    const size_t luid = s.find("_luid_"), eng = s.find("_eng_"), type = s.find("_engtype_");
    if (s.rfind("pid_", 0) || luid == std::string::npos || eng == std::string::npos || type == std::string::npos || luid > eng) return false;
    pid = (uint32_t)strtoul(s.c_str() + 4, nullptr, 10);
    card = s.substr(luid, eng - luid);
    const std::string t = s.substr(type + 9);
    if (t == "3D") engine = k3D;
    else if (!t.rfind("Compute", 0)) engine = kCompute;
    else if (!t.rfind("Copy", 0)) engine = kCopy;
    else if (!t.rfind("VideoEncode", 0) || !t.rfind("Video Encode", 0)) engine = kEncode;
    else return false;
    return true;
}

/// The counters added up by program and engine, on the card this program (`self`) uses most; `names`: each program's file name
inline Use add_up(const std::vector<Counter>& counters, uint32_t self, const std::map<uint32_t, std::string>& names) {
    Use u;
    std::map<std::string, double> mine;
    uint32_t pid = 0;
    std::string card, best;
    Engine e = k3D;
    for (const Counter& c : counters)
        if (parse(c.instance, pid, card, e) && pid == self) mine[card] += c.percent;
    double most = 0;
    for (const auto& [name, percent] : mine)
        if (percent > most) most = percent, best = name, u.found = true;
    if (!u.found) return u;
    for (const Counter& c : counters) {
        if (!parse(c.instance, pid, card, e) || card != best) continue;
        const auto it = names.find(pid);
        u.percent[pid == self ? kSelf : it == names.end() ? kOthers : who_is(it->second)][e] += c.percent;
    }
    return u;
}

inline std::string line(const Use& u) {
    static const char* const names[kWhos] = {"timeLink", "Windows' desktop", "a streaming host", "other programs"};
    std::string s;
    for (int w = 0; w < kWhos; w++) {
        char b[96];
        snprintf(b, sizeof b, "%s%s %.1f/%.1f/%.1f/%.1f", w ? ", " : "", names[w], u.percent[w][k3D], u.percent[w][kCompute],
                 u.percent[w][kCopy], u.percent[w][kEncode]);
        s += b;
    }
    return s;
}

}   // namespace gpu_programs
