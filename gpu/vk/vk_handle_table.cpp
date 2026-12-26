// SPDX-License-Identifier: GPL-3.0-or-later
// (timelink) A handle table's elements behind the game's own count of its records name no texture.
//
// A shader that picks a texture by an index of its own gets a descriptor array of HANDLE_TABLE_SIZE elements; the game's table
// holds as many records as the frame needs (OoT's light table: 3 in Kokiri Forest, about 20 in Castle Town by day, 40 by night).
// The records behind them are leftovers of earlier frames, whose handles name slots the game has released and given to other
// textures since: a 3840x2160 frame target, a 4096x4096 depth. No pixel asks for them (the lists a pixel's light index comes from
// hold only numbers under the count), but the draw fetched every element's texture, and a fetch uploads it from guest memory when
// a GPU buffer write has marked it: 4 to 8 GB in the 15 seconds after the pause menu closes. Those elements name nothing now, and
// are not computed. RX_VK_HANDLE_TABLE_COUNT=0: every element, as before.
//
// Ported from Longshot b9bd74a2 (https://git.magicbean.dev/MagicBeanDev/Longshot/pulls/2258), by Veix. Here in a file of its own
// and not in vk_shader.cpp's stage_handles: that file's bytes are part of the translator's stamp (nx2/translator_files.py), and a
// change there makes every player translate every program again.
#include <algorithm>
#include <cstdint>
#include <cstdlib>
#include <mutex>
#include <optional>
#include <vector>

#include "vk_internal.h"
#include "vk_shader.h"
#include "vk_state.h"

#include "timeLink_env.h"

namespace mkwvk {

uint32_t stage_cbuf_word(const NvnState& s, const Stage& st, uint32_t index, uint32_t offset);   // (vk_shader.cpp)

namespace {

/// How many of a table's elements are the game's. Taken only from a table that says it is one: records of one size from byte 16,
/// element k's handle inside record k, word 0 the number of records and word 2 the capacity, which must be the storage buffer's
/// size in whole records past the header, rounded down (the game's 1024-light buffer has 48 bytes over). Anything else: count.
/// off0, off1: the storage offsets elements 0 and 1 read their handles at; size: the storage buffer's; n, cap: its words 0 and 2
uint32_t handle_table_live(uint32_t count, uint32_t off0, uint32_t off1, uint64_t size, uint32_t n, uint32_t cap) {
    if (off1 <= off0) return count;
    const uint64_t record = off1 - off0;
    if (record < 4 || off0 < 16 || off0 - 16 >= record) return count;   // (the handle is not a word of record 0)
    if (!cap || size < 16 || (size - 16) / record != cap || n > cap) return count;   // (not that header, or not that buffer)
    return std::min(count, n);
}

bool handle_table_count_on() {   // (RX_VK_HANDLES_LIVE, a test, reads the handles from the game's memory now: not this table)
    static const bool on = [] {
        const char* const e = getenv("RX_VK_HANDLE_TABLE_COUNT");
        return !(e && *e && env_value_off(e)) && !env_on("RX_VK_HANDLES_LIVE");
    }();
    return on;
}

/// The elements of the table that are the game's; *capacity: the table's, for the log
uint32_t table_count(const NvnState& s, const Stage& st, uint32_t program, uint32_t count, uint32_t* capacity) {
    if (count < 2 || program >= st.info.handle_programs.size() || !handle_table_count_on()) return count;
    const auto& code = st.info.handle_programs[program];
    const auto read_cbuf = [&](u32 index, u32 offset) -> u32 { return stage_cbuf_word(s, st, index, offset); };
    // (the layout: the program run with each storage read's offset for its word, so no memory is read. One storage read in each
    // run (the program has no branches: a nested read shows as two); elements 0 and 1 give the record's size, element 2 and the
    // last must lie on the same line, so a masked or clamped index ((k & 7) * 96 + 16, min(k, 39) * 96 + 16), which would name
    // live records from elements behind the count, is bound whole)
    u32 table = ~0U, reads = 0;
    const auto read_offset = [&](u32 binding, u32 offset) -> u32 {
        table = binding, ++reads;
        return offset;
    };
    const auto offset_of = [&](u32 k) -> std::optional<u32> {
        reads = 0;
        const auto off = Shader::EvaluateHandleProgram(code, read_cbuf, read_offset, k);
        return reads == 1 ? off : std::nullopt;
    };
    const auto first = offset_of(0), second = offset_of(1);
    if (!first || !second || *second <= *first) return count;
    const u32 off0 = *first, off1 = *second;
    for (const u32 k : {2U, count - 1}) {
        if (k < 2 || k >= count) continue;
        const auto off = offset_of(k);
        if (!off || *off != off0 + k * (off1 - off0)) return count;
    }
    if (table >= st.info.storage_buffers_descriptors.size()) return count;
    if (off0 < 16 || off0 - 16 >= off1 - off0) return count;   // (a table of another shape: nothing more is read)
    const auto& d = st.info.storage_buffers_descriptors[table];
    const uint64_t base = read_cbuf(d.cbuf_index, d.cbuf_offset) | (uint64_t)read_cbuf(d.cbuf_index, d.cbuf_offset + 4) << 32;
    if (!base || (base & 15)) return count;   // (the offsets are from the address rounded down to 16)
    const uint64_t size = read_cbuf(d.cbuf_index, d.cbuf_offset + 8);
    // (words 0 to 2 in one read, and only from a read that succeeded: a failed one gives zeros, which would pass for an empty
    // table and leave every element unbound)
    uint32_t header[3]{};
    if (!ub_read(base, header, sizeof header)) return count;
    *capacity = header[2];
    return handle_table_live(count, off0, off1, size, header[0], header[2]);
}

} // namespace

void table_handles(const NvnState& s, const Stage& st, uint32_t program, uint32_t count, uint32_t* out, uint64_t key) {
    uint32_t capacity = 0;
    const uint32_t live = table_count(s, st, program, count, &capacity);
    if (live) stage_handles(s, st, program, live, out);
    if (live >= count) return;
    std::fill(out + live, out + count, 0u);
    // (once a program: which programs the count cuts, for a tester's log)
    static thread_local uint64_t last_told = ~0ULL;
    if (key == last_told) return;
    last_told = key;
    static std::mutex told_mu;
    static std::vector<uint64_t> told;
    std::lock_guard lk(told_mu);
    if (told.size() >= 64 || std::find(told.begin(), told.end(), key) != told.end()) return;
    told.push_back(key);
    logf("vk: handle table: program %016llx: %u of its %u elements are the game's (its table's count; capacity %u): the others "
         "name nothing (RX_VK_HANDLE_TABLE_COUNT=0: every element)", (unsigned long long)key, live, count, capacity);
}

} // namespace mkwvk
