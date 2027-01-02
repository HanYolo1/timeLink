// (timelink) The player's screenshots as PNG (vk_screenshot.cpp): 8 bits a channel (sRGB), or 16 for an HDR10 picture (PQ,
// Rec. 2020, said by a cICP chunk: PNG, third edition), compressed here with no library: rows filtered, then deflate with
// dynamic Huffman codes and a short match search, a fraction of the stored blocks vk_replay.cpp's write_png makes (a 4K
// picture of those is 25 MB, 50 MB in 16 bits). No Vulkan and no file in here: tests/test_screenshot.py reads what it makes.
#pragma once

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <queue>
#include <utility>
#include <vector>

namespace mkwvk::png_encode {

// ---- deflate (RFC 1951) ----
struct Bits {
    std::vector<uint8_t>& out;
    uint64_t acc = 0;
    int n = 0;
    void put(uint32_t v, int bits) {
        acc |= (uint64_t)v << n, n += bits;
        while (n >= 8) out.push_back((uint8_t)acc), acc >>= 8, n -= 8;
    }
    void flush() {
        if (n > 0) out.push_back((uint8_t)acc);
        acc = 0, n = 0;
    }
};

/// Code lengths of at most `limit` bits for the counts (0: not used), and the codes, their bits reversed as deflate sends them
template <size_t N>
void huffman(std::array<uint32_t, N> count, int limit, std::array<uint8_t, N>& len, std::array<uint16_t, N>& code) {
    // (a decoder may refuse a table of one code: at least two are given one)
    int used = 0;
    for (uint32_t c : count) used += c != 0;
    for (size_t i = 0; i < N && used < 2; i++)
        if (!count[i]) count[i] = 1, used++;
    for (;;) {
        len.fill(0);
        std::vector<int> parent(N, -1);   // (the leaves, then the nodes joined from them)
        using Node = std::pair<uint64_t, int>;
        std::priority_queue<Node, std::vector<Node>, std::greater<Node>> heap;
        for (size_t i = 0; i < N; i++)
            if (count[i]) heap.push({count[i], (int)i});
        while (heap.size() > 1) {
            const Node a = heap.top();
            heap.pop();
            const Node b = heap.top();
            heap.pop();
            const int at = (int)parent.size();
            parent.push_back(-1);
            parent[a.second] = parent[b.second] = at;
            heap.push({a.first + b.first, at});
        }
        int longest = 0;
        for (size_t i = 0; i < N; i++) {
            if (!count[i]) continue;
            int d = 0;
            for (int p = parent[i]; p >= 0; p = parent[p]) d++;
            len[i] = (uint8_t)std::min(d, 255), longest = std::max(longest, d);
        }
        if (longest <= limit) break;
        for (uint32_t& c : count)
            if (c) c = c / 2 + 1;   // (flatter counts make a shallower tree)
    }
    uint32_t next[17] = {}, of_len[17] = {};
    for (uint8_t l : len) of_len[l]++;
    of_len[0] = 0;
    for (int l = 1; l <= 16; l++) next[l] = (next[l - 1] + of_len[l - 1]) << 1;
    for (size_t i = 0; i < N; i++) {
        uint32_t c = len[i] ? next[len[i]]++ : 0, r = 0;
        for (int b = 0; b < len[i]; b++) r = r << 1 | (c >> b & 1);
        code[i] = (uint16_t)r;
    }
}

struct Tables {
    uint8_t len_sym[259] = {};      // (a match's length to its symbol, less 257)
    uint16_t len_base[29] = {}, dist_base[30] = {};
    uint8_t len_extra[29] = {}, dist_extra[30] = {};
    Tables() {
        for (int i = 0, at = 3; i < 28; i++) {
            len_extra[i] = (uint8_t)(i < 8 ? 0 : i / 4 - 1), len_base[i] = (uint16_t)at;
            for (int k = 0; k < 1 << len_extra[i] && at < 259; k++) len_sym[at++] = (uint8_t)i;
        }
        len_base[28] = 258, len_sym[258] = 28;
        for (int i = 0, at = 1; i < 30; i++) {
            dist_extra[i] = (uint8_t)(i < 4 ? 0 : i / 2 - 1), dist_base[i] = (uint16_t)at;
            at += 1 << dist_extra[i];
        }
    }
    int dist_sym(int d) const {
        if (d <= 4) return d - 1;
        int top = 31;
        while (!((d - 1) >> top)) top--;
        return top * 2 + ((d - 1) >> (top - 1) & 1);
    }
};

/// One block of tokens (a literal, or a match: length << 16 | distance), its Huffman tables before it
inline void block(Bits& bits, const std::vector<uint32_t>& tokens, bool last) {
    static const Tables t;
    std::array<uint32_t, 286> lc{};
    std::array<uint32_t, 30> dc{};
    for (uint32_t k : tokens) {
        if (k < 256) lc[k]++;
        else lc[257 + t.len_sym[k >> 16]]++, dc[t.dist_sym((int)(k & 0xFFFF))]++;
    }
    lc[256] = 1;
    std::array<uint8_t, 286> ll;
    std::array<uint16_t, 286> lcode;
    std::array<uint8_t, 30> dl;
    std::array<uint16_t, 30> dcode;
    huffman(lc, 15, ll, lcode);
    huffman(dc, 15, dl, dcode);
    // (the lengths, sent one by one with a code of their own; runs of 0 as 17 and 18)
    std::vector<std::pair<int, int>> seq;   // (symbol, extra value)
    std::vector<uint8_t> all(ll.begin(), ll.end());
    all.insert(all.end(), dl.begin(), dl.end());
    for (size_t i = 0; i < all.size();) {
        size_t run = 1;
        while (!all[i] && i + run < all.size() && !all[i + run] && run < 138) run++;
        if (run >= 11) seq.push_back({18, (int)run - 11});
        else if (run >= 3) seq.push_back({17, (int)run - 3});
        else run = 1, seq.push_back({all[i], 0});
        i += run;
    }
    std::array<uint32_t, 19> cc{};
    for (const auto& s : seq) cc[s.first]++;
    std::array<uint8_t, 19> cl;
    std::array<uint16_t, 19> ccode;
    huffman(cc, 7, cl, ccode);
    static const uint8_t order[19] = {16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15};
    bits.put(last ? 1 : 0, 1), bits.put(2, 2);
    bits.put(286 - 257, 5), bits.put(30 - 1, 5), bits.put(19 - 4, 4);
    for (uint8_t o : order) bits.put(cl[o], 3);
    for (const auto& s : seq) {
        bits.put(ccode[s.first], cl[s.first]);
        if (s.first == 18) bits.put((uint32_t)s.second, 7);
        else if (s.first == 17) bits.put((uint32_t)s.second, 3);
    }
    for (uint32_t k : tokens) {
        if (k < 256) {
            bits.put(lcode[k], ll[k]);
            continue;
        }
        const int n = (int)(k >> 16), d = (int)(k & 0xFFFF), ls = t.len_sym[n], ds = t.dist_sym(d);
        bits.put(lcode[257 + ls], ll[257 + ls]), bits.put((uint32_t)(n - t.len_base[ls]), t.len_extra[ls]);
        bits.put(dcode[ds], dl[ds]), bits.put((uint32_t)(d - t.dist_base[ds]), t.dist_extra[ds]);
    }
    bits.put(lcode[256], ll[256]);
}

/// The data as a zlib stream (RFC 1950)
inline std::vector<uint8_t> zlib(const std::vector<uint8_t>& in) {
    std::vector<uint8_t> out;
    out.reserve(in.size() / 2 + 1024);
    out.push_back(0x78), out.push_back(0x01);
    Bits bits{out};
    constexpr int kHashBits = 15, kWindow = 32768, kTries = 6, kGood = 32;
    std::vector<int64_t> head((size_t)1 << kHashBits, -1), prev(kWindow, -1);
    const size_t n = in.size();
    const uint8_t* p = in.data();
    const auto hash = [&](size_t i) {
        uint32_t v;
        std::memcpy(&v, p + i, 4);
        return v * 2654435761u >> (32 - kHashBits);
    };
    const auto insert = [&](size_t i) {
        if (i + 4 > n) return;
        const uint32_t h = hash(i);
        prev[i & (kWindow - 1)] = head[h], head[h] = (int64_t)i;
    };
    std::vector<uint32_t> tokens;
    constexpr size_t kBlock = 1 << 16;
    tokens.reserve(kBlock);
    for (size_t i = 0; i < n;) {
        int best = 0, dist = 0;
        if (i + 4 <= n) {
            const int most = (int)std::min<size_t>(258, n - i);
            int64_t at = head[hash(i)];
            for (int k = 0; k < kTries && at >= 0 && (int64_t)i - at < kWindow; k++) {
                if (!best || (best < most && p[at + best] == p[i + best])) {
                    int m = 0;
                    while (m < most && p[at + m] == p[i + m]) m++;
                    if (m > best) best = m, dist = (int)((int64_t)i - at);
                    if (best >= kGood) break;
                }
                const int64_t before = prev[at & (kWindow - 1)];
                if (before >= at) break;   // (its place in the window was taken again)
                at = before;
            }
        }
        if (best >= 4) {
            tokens.push_back((uint32_t)best << 16 | (uint32_t)dist);
            for (int k = 0; k < best; k++) insert(i + k);
            i += best;
        } else {
            tokens.push_back(p[i]);
            insert(i++);
        }
        if (tokens.size() == kBlock) block(bits, tokens, false), tokens.clear();
    }
    block(bits, tokens, true);
    bits.flush();
    uint32_t a = 1, b = 0;
    for (size_t i = 0; i < n;) {
        for (const size_t end = std::min(n, i + 5552); i < end; i++) a += p[i], b += a;
        a %= 65521, b %= 65521;
    }
    for (int s : {8, 0}) out.push_back((uint8_t)(b >> s));
    for (int s : {8, 0}) out.push_back((uint8_t)(a >> s));
    return out;
}

// ---- PNG ----
inline uint32_t crc(const uint8_t* p, size_t n, uint32_t c) {
    static const std::array<uint32_t, 256> table = [] {
        std::array<uint32_t, 256> t{};
        for (uint32_t i = 0; i < 256; i++) {
            uint32_t k = i;
            for (int j = 0; j < 8; j++) k = k & 1 ? 0xEDB88320u ^ (k >> 1) : k >> 1;
            t[i] = k;
        }
        return t;
    }();
    for (size_t i = 0; i < n; i++) c = table[(c ^ p[i]) & 0xFF] ^ (c >> 8);
    return c;
}

/// The whole file. row(y, dst) writes a row's RGB: 3 bytes a pixel, or 6 with hdr10 (16 bits, big end first, PQ codes in
/// Rec. 2020)
template <class Row>
std::vector<uint8_t> encode(uint32_t w, uint32_t h, bool hdr10, Row row) {
    const size_t bpp = hdr10 ? 6 : 3, stride = (size_t)w * bpp;
    std::vector<uint8_t> raw;
    raw.reserve((stride + 1) * h);
    // (one byte pixel of nothing to the left, a row of nothing above the first: the filters need no edge cases)
    std::vector<uint8_t> rows[2] = {std::vector<uint8_t>(stride + bpp), std::vector<uint8_t>(stride + bpp)}, tried[3];
    for (auto& t : tried) t.resize(stride);
    for (uint32_t y = 0; y < h; y++) {
        uint8_t* const x = rows[y & 1].data() + bpp;
        const uint8_t* const up = rows[~y & 1].data() + bpp;
        row(y, x);
        uint64_t sum[3] = {};
        for (size_t i = 0; i < stride; i++) {
            const int a = x[(ptrdiff_t)i - (ptrdiff_t)bpp], b = up[i], c = up[(ptrdiff_t)i - (ptrdiff_t)bpp];
            const int pa = std::abs(b - c), pb = std::abs(a - c), pc = std::abs(a + b - 2 * c);
            const int paeth = pa <= pb && pa <= pc ? a : pb <= pc ? b : c;
            tried[0][i] = (uint8_t)(x[i] - a), tried[1][i] = (uint8_t)(x[i] - b), tried[2][i] = (uint8_t)(x[i] - paeth);
            for (int k = 0; k < 3; k++) sum[k] += (uint64_t)std::abs((int)(int8_t)tried[k][i]);
        }
        const int k = sum[0] <= sum[1] && sum[0] <= sum[2] ? 0 : sum[1] <= sum[2] ? 1 : 2;
        static const uint8_t type[3] = {1, 2, 4};   // (Sub, Up, Paeth)
        raw.push_back(type[k]);
        raw.insert(raw.end(), tried[k].begin(), tried[k].end());
    }
    const std::vector<uint8_t> z = zlib(raw);
    raw = {};
    std::vector<uint8_t> out = {0x89, 'P', 'N', 'G', 13, 10, 26, 10};
    out.reserve(z.size() + 256);
    const auto be32 = [&](uint32_t v) {
        for (int s = 24; s >= 0; s -= 8) out.push_back((uint8_t)(v >> s));
    };
    const auto chunk = [&](const char* name, const uint8_t* d, size_t n) {
        be32((uint32_t)n);
        const size_t from = out.size();
        out.insert(out.end(), name, name + 4);
        if (n) out.insert(out.end(), d, d + n);
        be32(~crc(out.data() + from, n + 4, 0xFFFFFFFFu));
    };
    const uint8_t ihdr[13] = {(uint8_t)(w >> 24), (uint8_t)(w >> 16), (uint8_t)(w >> 8), (uint8_t)w,
                              (uint8_t)(h >> 24), (uint8_t)(h >> 16), (uint8_t)(h >> 8), (uint8_t)h, (uint8_t)(hdr10 ? 16 : 8), 2, 0, 0, 0};
    chunk("IHDR", ihdr, sizeof ihdr);
    if (hdr10) {
        static const uint8_t cicp[4] = {9, 16, 0, 1};   // (Rec. 2020 primaries, PQ, RGB, full range: ITU-T H.273)
        static const uint8_t sbit[3] = {10, 10, 10};
        chunk("cICP", cicp, sizeof cicp);
        chunk("sBIT", sbit, sizeof sbit);
    } else {
        static const uint8_t srgb[1] = {0};
        chunk("sRGB", srgb, sizeof srgb);
    }
    constexpr size_t kIdat = 1 << 20;
    for (size_t at = 0; at < z.size(); at += kIdat) chunk("IDAT", z.data() + at, std::min(kIdat, z.size() - at));
    chunk("IEND", nullptr, 0);
    return out;
}

// ---- the HDR10 picture for an SDR screen ----
/// PQ codes (10 bits, Rec. 2020) to 8-bit sRGB: the paper white is SDR's, light up to three quarters of it as it is, and what is
/// brighter eased into the quarter left, by the brightest channel, so that the hue keeps
class ToSdr {
    std::array<float, 1024> light;         // (a code's light, 1: the paper white)
    std::array<uint8_t, 4096> encoded;     // (sRGB's curve)
public:
    explicit ToSdr(float white_nits) {
        for (int i = 0; i < 1024; i++) {
            const double e = std::pow(i / 1023.0, 1 / 78.84375);
            const double l = std::pow(std::max(e - 0.8359375, 0.0) / (18.8515625 - 18.6875 * e), 1 / 0.1593017578125);
            light[i] = (float)(l * 10000 / white_nits);
        }
        for (int i = 0; i < 4096; i++) {
            const double c = i / 4095.0;
            encoded[i] = (uint8_t)std::lround(255 * (c <= 0.0031308 ? c * 12.92 : 1.055 * std::pow(c, 1 / 2.4) - 0.055));
        }
    }
    void pixel(uint32_t a2b10g10r10, uint8_t* rgb) const {
        const float r = light[a2b10g10r10 & 1023], g = light[a2b10g10r10 >> 10 & 1023], b = light[a2b10g10r10 >> 20 & 1023];
        // (Rec. 2020's primaries to Rec. 709's, ITU-R BT.2087; a colour outside them is cut to their edge)
        float c[3] = {1.6605f * r - 0.5876f * g - 0.0728f * b, -0.1246f * r + 1.1329f * g - 0.0083f * b,
                      -0.0182f * r - 0.1006f * g + 1.1187f * b};
        for (float& v : c) v = std::max(v, 0.0f);
        const float top = std::max({c[0], c[1], c[2]}), knee = 0.75f;
        float k = 1;
        if (top > knee) k = (knee + (1 - knee) * (top - knee) / (top - knee + (1 - knee))) / top;
        for (int i = 0; i < 3; i++) rgb[i] = encoded[(int)(std::min(c[i] * k, 1.0f) * 4095 + 0.5f)];
    }
};

}  // namespace mkwvk::png_encode
