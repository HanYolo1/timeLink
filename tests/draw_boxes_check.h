// What the checks of gpu/vk/draw_box.h need of a test framework: cases that run one after another, checks that are counted, and a
// requirement that ends its case (tests/test_draw_boxes.py).
#pragma once
#include <algorithm>
#include <array>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <functional>
#include <memory>
#include <random>
#include <string>
#include <unordered_map>
#include <utility>
#include <vector>

struct Case { const char* name; void (*run)(); };
inline std::vector<Case>& cases() { static std::vector<Case> v; return v; }
inline int& failed() { static int n = 0; return n; }
struct AddCase { AddCase(const char* name, void (*run)()) { cases().push_back({name, run}); } };
struct EndCase {};
#define CASE_2(n) case_##n
#define CASE_1(n) CASE_2(n)
#define CASE_ADD_2(n) add_##n
#define CASE_ADD_1(n) CASE_ADD_2(n)
#define TEST_CASE(what) \
    static void CASE_1(__LINE__)(); \
    static const AddCase CASE_ADD_1(__LINE__)(what, CASE_1(__LINE__)); \
    static void CASE_1(__LINE__)()
#define CHECK(x) ((x) ? (void)0 : (void)(failed()++, std::printf("FAIL: line %d: %s\n", __LINE__, #x)))
#define REQUIRE(x) do { if (!(x)) { CHECK(x); throw EndCase{}; } } while (0)
#define INFO(x) ((void)(x))

int main() {
    for (const Case& c : cases()) {
        const int before = failed();
        try { c.run(); } catch (const EndCase&) {}
        if (failed() != before) std::printf("FAIL: %s\n", c.name);
    }
    if (!failed()) std::printf("%zu cases: ok\n", cases().size());
    return failed() != 0;
}
