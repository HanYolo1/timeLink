"""Every allocation names its video memory priority (gpu/vk/memory_priority.h).

VMA's VmaPoolCreateInfo and VmaAllocationCreateInfo start at priority 0, the lowest there is, not at Vulkan's default of 0.5.
With VK_EXT_memory_priority on, one left unset would mark its memory as the first to leave video memory. So each one made in
vk_vma.cpp must set it, render targets must come before textures, and the extension's feature must be asked for and checked.

python -I -B tests/test_memory_priority.py
"""
from pathlib import Path
import re
import unittest

VK = Path(__file__).resolve().parents[1] / "gpu" / "vk"


class MemoryPriorityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.vma = (VK / "vk_vma.cpp").read_text(encoding="utf-8")
        cls.main = (VK / "vk_main.cpp").read_text(encoding="utf-8")
        cls.rule = (VK / "memory_priority.h").read_text(encoding="utf-8")

    def functions(self):
        """vk_vma.cpp cut after each closing brace at column 0: one function a part"""
        return self.vma.split("\n}")

    def test_no_struct_is_left_at_vmas_zero(self):
        pools = infos = 0
        for body in self.functions():
            for kind, name in re.findall(r"\b(VmaPoolCreateInfo|VmaAllocationCreateInfo) (\w+)\{\}", body):
                # (an info only asked which memory type fits allocates nothing)
                if kind == "VmaAllocationCreateInfo" and "vmaFindMemoryTypeIndex" in body and not re.search(
                        r"vma(Create|Allocate)\w*\([^;]*&%s\b" % name, body):
                    continue
                if re.search(r"\b%s\.pool = " % name, body):   # (a pool's allocation: the pool's number counts)
                    continue
                pools += kind == "VmaPoolCreateInfo"
                infos += kind == "VmaAllocationCreateInfo"
                self.assertRegex(body, r"\b%s\.priority = " % name, body.strip()[:200])
        self.assertGreaterEqual(pools, 3)
        self.assertGreaterEqual(infos, 6)

    def test_render_targets_stay_longest_and_the_rest_keeps_vulkans_default(self):
        value = {k: float(v) for k, v in re.findall(r"constexpr float (k\w+) = ([\d.]+)f;", self.rule)}
        self.assertEqual(value, {"kTargets": 1.0, "kDefault": 0.5})
        self.assertIn("(textures || (dedicated && !target)) ? memory_priority::kDefault : memory_priority::kTargets", self.vma)

    def test_the_feature_is_asked_for_checked_and_has_a_switch(self):
        self.assertIn('getenv("RX_VK_MEMORY_PRIORITY")', self.main)
        self.assertIn("optional(VK_EXT_MEMORY_PRIORITY_EXTENSION_NAME, dev.memory_priority)", self.main)
        ask = self.main.index("*tail = &mem_priority")
        query = self.main.index("vkGetPhysicalDeviceFeatures2(dev.physical, &f);")
        check = self.main.index("dev.memory_priority && mem_priority.memoryPriority")
        self.assertTrue(ask < query < check)
        self.assertIn("dev.memory_priority ? VMA_ALLOCATOR_CREATE_EXT_MEMORY_PRIORITY_BIT : 0", self.vma)


if __name__ == "__main__":
    unittest.main()
