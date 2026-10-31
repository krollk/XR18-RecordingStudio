#pragma once
#include <algorithm>
#include <cstdint>

inline double loop_fade_gain(uint64_t at, uint64_t first, uint64_t end, uint64_t fade) {
    fade = std::min(fade, (end - first) / 2);
    if (!fade) return 1.0;
    double gain = std::min(1.0, double(end - at - 1) / fade);
    return at >= first ? std::min(gain, double(at - first) / fade) : gain;
}

inline int32_t transition_sample(int32_t before, int32_t after, double gain) {
    return static_cast<int32_t>(before * (1 - gain) + after * gain);
}
