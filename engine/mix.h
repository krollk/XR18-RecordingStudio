#pragma once
#include <array>
#include <atomic>
#include <cmath>
#include <algorithm>
#include <cstdint>
#include <stdexcept>
#include <nlohmann/json.hpp>

// This coefficient calculation is shared by audition and the offline renderer.
struct MixCoefficients {
    std::array<double, 18> left{}, right{};
};
inline MixCoefficients mix_coefficients(const nlohmann::json& mix) {
    auto number = [](const nlohmann::json& v, double lo, double hi) {
        if (!v.is_number()) throw std::runtime_error("Invalid mix number");
        double n = v.get<double>();
        if (!std::isfinite(n) || n < lo || n > hi) throw std::runtime_error("Mix value outside supported range");
        return n;
    };
    MixCoefficients result;
    double master = std::pow(10., number(mix.at("master_db"), -60, 12) / 20.);
    const auto& channels = mix.at("channels");
    if (!channels.is_array() || channels.empty() || channels.size() > 18) throw std::runtime_error("Invalid mix channels");
    bool solo = false;
    for (const auto& c : channels) {
        if (!c.at("solo").is_boolean() || !c.at("mute").is_boolean()) throw std::runtime_error("Invalid mute or solo");
        solo |= c.at("solo").get<bool>();
    }
    std::array<bool, 18> used{};
    for (const auto& c : channels) {
        if (!c.at("input").is_number_integer()) throw std::runtime_error("Invalid mix input");
        int input = c.at("input");
        if (input < 1 || input > 18 || used[input-1]) throw std::runtime_error("Invalid or duplicate mix input");
        used[input-1] = true;
        double gain = master * std::pow(10., number(c.at("gain_db"), -120, 12) / 20.);
        double pan = number(c.at("pan"), -1, 1);
        if (c.at("mute").get<bool>() || (solo && !c.at("solo").get<bool>())) gain = 0;
        result.left[input-1] = gain * std::cos((pan+1)*3.14159265358979323846/4);
        result.right[input-1] = gain * std::sin((pan+1)*3.14159265358979323846/4);
    }
    return result;
}

// Single command writer. A bounded seqlock read never waits on the audio thread.
struct LiveMix {
    std::array<std::atomic<double>, 18> left{}, right{};
    std::atomic<unsigned> version{0};
    MixCoefficients current{}, target{};
    double protection = 1;
    std::atomic<double> reduction{0};
    std::array<std::atomic<float>, 18> peaks{};
    void publish(const MixCoefficients& value) {
        version.fetch_add(1);
        for (size_t i=0;i<18;++i) { left[i]=value.left[i]; right[i]=value.right[i]; }
        version.fetch_add(1);
    }
    void reset(const MixCoefficients& value) {
        publish(value); current=target=value; protection=1; reduction=0;
        for (auto& p : peaks) p=0;
    }
    void process(int32_t* data, size_t frames, int rate) {
        auto before=version.load();
        MixCoefficients next;
        for (size_t i=0;i<18;++i) { next.left[i]=left[i]; next.right[i]=right[i]; }
        if (!(before&1) && before==version.load()) target=next;
        const double smooth=1-std::exp(-1./(.005*rate));
        const double release=1-std::exp(-1./(.25*rate));
        std::array<double,18> peak{};
        double worst=1;
        for (size_t f=0;f<frames;++f) {
            double l=0,r=0;
            for (size_t c=0;c<18;++c) {
                current.left[c] += (target.left[c]-current.left[c])*smooth;
                current.right[c] += (target.right[c]-current.right[c])*smooth;
                double sample=double(data[f*18+c])/2147483648.;
                l+=sample*current.left[c]; r+=sample*current.right[c];
                peak[c]=std::max(peak[c], std::abs(sample)*std::hypot(current.left[c],current.right[c]));
                data[f*18+c]=0;
            }
            double level=std::max(std::abs(l),std::abs(r));
            double required=level>.891250938 ? .891250938/level : 1.;
            protection=required<protection ? required : std::min(required,protection+(1-protection)*release);
            worst=std::min(worst,protection);
            data[f*18+16]=static_cast<int32_t>(std::clamp(l*protection,-.999999, .999999)*2147483648.);
            data[f*18+17]=static_cast<int32_t>(std::clamp(r*protection,-.999999, .999999)*2147483648.);
        }
        for(size_t c=0;c<18;++c) peaks[c]=peak[c];
        reduction=20*std::log10(worst);
    }
};
