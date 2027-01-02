// (timelink) What Windows (and a driver elsewhere) should keep in video memory when it runs short: VK_EXT_memory_priority's
// number for each kind of allocation (0 to 1, higher stays longer; 0.5 is Vulkan's default for memory that names none).
//
// Without it every block weighs the same. When another program takes video memory, what is moved out to system memory may
// then be a render target, which every frame writes and reads back over PCIe, as soon as a texture nobody looks at.
//
// VMA takes the number from the pool for a pool's blocks, from the allocation for a dedicated one, and uses 0.5 for its own
// blocks. Both structs start at 0, the LOWEST priority, not at the default: with the extension on, every one that is filled
// in must name its number (tests/test_memory_priority.py).
#pragma once

namespace memory_priority {

constexpr float kTargets = 1.0f;    // render targets, and the upscalers' and frame generation's images: used every frame
constexpr float kDefault = 0.5f;    // everything else: sampled textures, the buffers the GPU reads, upload memory

} // namespace memory_priority
