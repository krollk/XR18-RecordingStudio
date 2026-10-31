#include <alsa/asoundlib.h>
#include <sndfile.h>
#include <nlohmann/json.hpp>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <unistd.h>
#include <poll.h>
#include <signal.h>
#include <fcntl.h>
#include <algorithm>
#include <cstdint>
#include <cstdio>
#include <atomic>
#include <array>
#include <chrono>
#include <cmath>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <memory>
#include <mutex>
#include <regex>
#include <stdexcept>
#include <thread>
#include <vector>
#include "transitions.h"
#include "mix.h"

using json = nlohmann::json;
namespace fs = std::filesystem;
using namespace std::chrono_literals;
constexpr size_t CHANNELS = 18, PERIOD = 1024, QUEUE = 128;
constexpr double PI = 3.14159265358979323846;
std::atomic<bool> exiting{false};
void signal_handler(int) { exiting = true; }
void require(bool value, const std::string& message) { if (!value) throw std::runtime_error(message); }
void alsa_ok(int result) { if (result < 0) throw std::runtime_error(snd_strerror(result)); }
std::string audio_name(int input, const json& filenames) {
    char legacy[32]; std::snprintf(legacy, sizeof legacy, "ch-%02d.wav", input);
    std::string name = filenames.value(std::to_string(input), std::string(legacy));
    require(std::regex_match(name, std::regex("(ch-[0-9]{2}|input[0-9]+-[a-z0-9_]+)\\.wav")) &&
            (name == legacy || name.rfind("input" + std::to_string(input) + "-", 0) == 0), "Invalid audio filename");
    return name;
}

struct Sound {
    SNDFILE* file = nullptr;
    SF_INFO info{};
    Sound(const fs::path& path, int mode, int channels = 1, int rate = 48000, int format = SF_FORMAT_RF64 | SF_FORMAT_PCM_24) {
        if (mode == SFM_WRITE) { info.channels = channels; info.samplerate = rate; info.format = format; }
        file = sf_open(path.c_str(), mode, &info);
        require(file, "Cannot open audio file: " + path.string() + ": " + sf_strerror(nullptr));
    }
    ~Sound() { if (file) sf_close(file); }
    void sync() {
        sf_command(file, SFC_UPDATE_HEADER_NOW, nullptr, 0);
        sf_write_sync(file);
        require(sf_error(file) == SF_ERR_NO_ERROR, sf_strerror(file));
    }
    void close() {
        if (file) { auto p = file; file = nullptr; require(sf_close(p) == 0, "Failed finalising audio file"); }
    }
};

struct Pcm {
    snd_pcm_t* handle = nullptr;
    snd_pcm_format_t format = SND_PCM_FORMAT_S32_LE;
    std::vector<unsigned char> packed;
    Pcm(const std::string& device, bool capture, int rate, bool simulate) : packed(PERIOD * CHANNELS * 3) {
        if (simulate) return;
        alsa_ok(snd_pcm_open(&handle, device.c_str(), capture ? SND_PCM_STREAM_CAPTURE : SND_PCM_STREAM_PLAYBACK, SND_PCM_NONBLOCK));
        try {
            snd_pcm_hw_params_t* capabilities;
            snd_pcm_hw_params_alloca(&capabilities);
            alsa_ok(snd_pcm_hw_params_any(handle, capabilities));
            if (snd_pcm_hw_params_test_format(handle, capabilities, format) < 0)
                format = SND_PCM_FORMAT_S24_3LE;
            int result = snd_pcm_set_params(handle, format, SND_PCM_ACCESS_RW_INTERLEAVED, CHANNELS, rate, 0, 100000);
            if (result < 0) {
                format = SND_PCM_FORMAT_S24_3LE;
                result = snd_pcm_set_params(handle, format, SND_PCM_ACCESS_RW_INTERLEAVED, CHANNELS, rate, 0, 100000);
            }
            alsa_ok(result);
            snd_pcm_hw_params_t* params;
            snd_pcm_hw_params_alloca(&params);
            alsa_ok(snd_pcm_hw_params_current(handle, params));
            unsigned actual = 0;
            alsa_ok(snd_pcm_hw_params_get_rate(params, &actual, nullptr));
            require(actual == static_cast<unsigned>(rate), "Device sample rate does not match the requested rate");
        } catch (...) { snd_pcm_close(handle); handle = nullptr; throw; }
    }
    ~Pcm() { if (handle) snd_pcm_close(handle); }
    long read(int32_t* data) {
        long n = snd_pcm_readi(handle, format == SND_PCM_FORMAT_S32_LE ? static_cast<void*>(data) : packed.data(), PERIOD);
        if (n > 0 && format == SND_PCM_FORMAT_S24_3LE) {
            for (long i = 0; i < n * static_cast<long>(CHANNELS); ++i) {
                uint32_t v = packed[3*i] | uint32_t(packed[3*i+1]) << 8 | uint32_t(packed[3*i+2]) << 16;
                data[i] = static_cast<int32_t>(v << 8);
            }
        }
        return n;
    }
    long write(const int32_t* data, size_t frames) {
        if (format == SND_PCM_FORMAT_S32_LE) return snd_pcm_writei(handle, data, frames);
        for (size_t i = 0; i < frames * CHANNELS; ++i) {
            uint32_t v = static_cast<uint32_t>(data[i]) >> 8;
            packed[3*i] = v; packed[3*i+1] = v >> 8; packed[3*i+2] = v >> 16;
        }
        return snd_pcm_writei(handle, packed.data(), frames);
    }
};

struct Block { std::array<int32_t, PERIOD * CHANNELS> data{}; size_t frames = 0; uint64_t position = 0; };
// One producer and one consumer; no file operations, allocation, or mutex on
// the capture path. A full queue is an explicit failure, never a silent drop.
struct Ring {
    std::array<Block, QUEUE> blocks;
    std::atomic<size_t> head{0}, tail{0};
    Block* write() { return head.load() - tail.load(std::memory_order_acquire) < QUEUE ? &blocks[head.load() % QUEUE] : nullptr; }
    void push() { head.fetch_add(1, std::memory_order_release); }
    Block* read() { return tail.load() < head.load(std::memory_order_acquire) ? &blocks[tail.load() % QUEUE] : nullptr; }
    void pop() { tail.fetch_add(1, std::memory_order_release); }
    void reset() { head = 0; tail = 0; }
    size_t queued() { return head.load(std::memory_order_acquire) - tail.load(std::memory_order_acquire); }
};

class Engine {
    std::string device;
    bool simulate;
    uint64_t fail_after;
    std::mutex mutex;
    std::string mode = "idle", error;
    std::thread worker;
    std::atomic<bool> stopping{false}, paused{false};
    std::atomic<int64_t> seek_frame{-1};
    std::atomic<uint64_t> frames{0}, xruns{0};
    uint64_t play_total = 0, loop_start = 0, loop_end = 0;
    bool loop_enabled = false;
    std::array<std::atomic<float>, CHANNELS> peaks{};
    std::array<std::atomic<float>, CHANNELS> held_peaks{};
    std::array<std::atomic<uint64_t>, CHANNELS> clipped_samples{};
    std::atomic<double> transition_ms{0};
    int rate = 48000;
    bool audition = false;
    LiveMix live_mix;

    void failure(const std::string& message) {
        std::lock_guard<std::mutex> guard(mutex);
        if (error.empty()) error = message;
    }
    void finished() { std::lock_guard<std::mutex> guard(mutex); mode = "idle"; for (auto& p : peaks) p = 0; }
    void reset(const std::string& next, int new_rate) {
        stop();
        { std::lock_guard<std::mutex> guard(mutex); error.clear(); mode = next; }
        rate = new_rate; frames = 0; xruns = 0; stopping = false; paused = false; seek_frame = -1;
        for (auto& p : peaks) p = 0;
        for (auto& p : held_peaks) p = 0;
        for (auto& c : clipped_samples) c = 0;
    }
    void meter(const int32_t* data, size_t n) {
        for (size_t c = 0; c < CHANNELS; ++c) {
            double peak = 0;
            uint64_t clipped = 0;
            for (size_t i = 0; i < n; ++i) {
                double level = std::abs(double(data[i*CHANNELS+c])) / 2147483648.0;
                peak = std::max(peak, level);
                if (level >= .99997) ++clipped;
            }
            peaks[c] = static_cast<float>(peak);
            held_peaks[c] = std::max(held_peaks[c].load(), static_cast<float>(peak));
            clipped_samples[c].fetch_add(clipped);
        }
    }
    void capture(std::unique_ptr<Pcm> pcm, std::vector<int> channels, fs::path directory, json filenames, uint64_t reserve) {
        auto ring = std::make_unique<Ring>();
        std::atomic<bool> done{false}, writer_failed{false};
        std::thread writer;
        std::vector<std::unique_ptr<Sound>> files;
        try {
            for (int c : channels) {
                files.push_back(std::make_unique<Sound>(directory / audio_name(c, filenames), SFM_WRITE, 1, rate));
            }
            if (!files.empty()) {
                writer = std::thread([&, reserve] {
                    try {
                        std::array<int32_t, PERIOD> mono{};
                        uint64_t checkpoint = 0;
                        while (!done || ring->read()) {
                            auto block = ring->read();
                            if (!block) { std::this_thread::sleep_for(1ms); continue; }
                            for (size_t c = 0; c < channels.size(); ++c) {
                                for (size_t i = 0; i < block->frames; ++i) mono[i] = block->data[i*CHANNELS+channels[c]-1];
                                require(sf_writef_int(files[c]->file, mono.data(), block->frames) == static_cast<sf_count_t>(block->frames), "Disk write failed");
                            }
                            frames += block->frames;
                            ring->pop();
                            if (frames.load() - checkpoint >= static_cast<uint64_t>(rate)) {
                                for (auto& file : files) file->sync();
                                struct statvfs space{};
                                require(statvfs(directory.c_str(), &space) == 0, "Recording drive disappeared");
                                require(uint64_t(space.f_bavail) * space.f_frsize > reserve, "Recording drive reached its free-space reserve");
                                checkpoint = frames;
                            }
                        }
                        for (auto& file : files) { file->sync(); file->close(); }
                    } catch (const std::exception& e) { failure(e.what()); writer_failed = true; }
                });
            }
            std::array<int32_t, PERIOD * CHANNELS> data{};
            uint64_t captured = 0;
            auto due = std::chrono::steady_clock::now();
            auto last_audio = due;
            // Nonblocking capture does not necessarily auto-start on readi.
            // Start only after the disk writer is ready, so arming and recording
            // both receive actual USB frames instead of remaining PREPARED.
            if (pcm->handle) alsa_ok(snd_pcm_start(pcm->handle));
            while (!stopping && !writer_failed) {
                long count;
                if (simulate) {
                    count = PERIOD;
                    for (size_t i = 0; i < PERIOD; ++i)
                        for (size_t c = 0; c < CHANNELS; ++c)
                            data[i*CHANNELS+c] = static_cast<int32_t>(std::sin(2*PI*(110 + c*37)*(captured+i)/rate) * 0.15 * 2147483647.0);
                    due += std::chrono::microseconds(PERIOD * 1000000 / rate);
                    std::this_thread::sleep_until(due);
                } else {
                    count = pcm->read(data.data());
                    if (count == -EAGAIN) {
                        require(std::chrono::steady_clock::now()-last_audio < 2s, "Capture timed out without audio frames");
                        alsa_ok(snd_pcm_wait(pcm->handle, 100)); continue;
                    }
                    if (count == -EPIPE) { ++xruns; throw std::runtime_error("Capture overrun: take is incomplete"); }
                    alsa_ok(static_cast<int>(count));
                }
                if (!count) continue;
                last_audio = std::chrono::steady_clock::now();
                captured += count;
                meter(data.data(), count);
                if (fail_after && captured >= fail_after) throw std::runtime_error("Simulated device disconnection");
                if (files.empty()) { frames = captured; continue; }
                auto block = ring->write();
                require(block, "Disk queue full: take is incomplete");
                std::copy_n(data.data(), count * CHANNELS, block->data.data());
                block->frames = count;
                ring->push();
            }
            done = true;
            if (writer.joinable()) writer.join();
        } catch (const std::exception& e) {
            failure(e.what()); done = true;
            if (writer.joinable()) writer.join();
        }
        finished();
    }
    void playback(std::unique_ptr<Pcm> pcm, json tracks, uint64_t total) {
        auto ring = std::make_unique<Ring>();
        std::atomic<bool> reader_stop{false}, reader_done{false};
        std::thread reader;
        auto launch_reader = [&](uint64_t start) {
            reader_stop = false; reader_done = false;
            reader = std::thread([&, start] {
                try {
                    std::vector<std::unique_ptr<Sound>> files;
                    std::vector<std::vector<int>> outputs;
                    for (auto& track : tracks) {
                        auto file = std::make_unique<Sound>(track.at("path").get<std::string>(), SFM_READ);
                        require(file->info.samplerate == rate && file->info.channels == static_cast<int>(track.at("outputs").size()) &&
                                static_cast<uint64_t>(file->info.frames) == total, "Playback tracks have mismatched formats or lengths");
                        require(sf_seek(file->file, start, SEEK_SET) == static_cast<sf_count_t>(start), "Seek failed");
                        auto mapping = track.at("outputs").get<std::vector<int>>();
                        for (auto& output : mapping) --output;
                        outputs.push_back(std::move(mapping));
                        files.push_back(std::move(file));
                    }
                    std::array<int32_t, PERIOD * CHANNELS> data{};
                    for (uint64_t position = start; !reader_stop; ) {
                        uint64_t first, end; bool repeat;
                        { std::lock_guard<std::mutex> guard(mutex); first = loop_start; end = loop_end; repeat = loop_enabled; }
                        if (repeat && position >= end) {
                            position = first;
                            for (auto& file : files) require(sf_seek(file->file, position, SEEK_SET) == static_cast<sf_count_t>(position), "Loop seek failed");
                        }
                        if (position >= total) break;
                        auto block = ring->write();
                        if (!block) { std::this_thread::sleep_for(1ms); continue; }
                        block->data.fill(0);
                        block->frames = std::min<uint64_t>(PERIOD, (repeat ? end : total)-position);
                        block->position = position;
                        for (size_t t = 0; t < files.size(); ++t) {
                            auto& file = files[t];
                            require(sf_readf_int(file->file, data.data(), block->frames) == static_cast<sf_count_t>(block->frames), "Playback disk read failed");
                            for (size_t i = 0; i < block->frames; ++i)
                                for (int c = 0; c < file->info.channels; ++c) {
                                    block->data[i*CHANNELS+outputs[t][c]] = data[i*file->info.channels+c];
                                }
                        }
                        // Equal timing on every channel preserves multitrack phase.
                        // Short fades are optional; the original files stay untouched.
                        uint64_t fade = transition_ms.load() * rate / 1000;
                        if (repeat && fade) {
                            fade = std::min(fade, (end - first) / 2);
                            for (size_t i = 0; i < block->frames && fade; ++i) {
                                auto at = position + i;
                                double gain = loop_fade_gain(at, first, end, fade);
                                for (size_t c = 0; c < CHANNELS; ++c)
                                    block->data[i*CHANNELS+c] = static_cast<int32_t>(block->data[i*CHANNELS+c] * gain);
                            }
                        }
                        position += block->frames;
                        ring->push();
                    }
                } catch (const std::exception& e) { failure(e.what()); }
                reader_done = true;
            });
        };
        try {
            launch_reader(frames.load());
            bool prefilling = true;
            std::array<int32_t, PERIOD * CHANNELS> silence{};
            std::array<int32_t, CHANNELS> last_sample{}, transition_from{};
            uint64_t transition_left = 0, transition_length = 0;
            auto last_write = std::chrono::steady_clock::now();
            auto write_audio = [&](const int32_t* data, size_t count) {
                long written = pcm->write(data, count);
                if (written == -EAGAIN || written == 0) {
                    require(std::chrono::steady_clock::now() - last_write < 2s,
                            "Playback device stopped accepting audio");
                    alsa_ok(snd_pcm_wait(pcm->handle, 20));
                    return 0L;
                }
                if (written == -EPIPE) { ++xruns; throw std::runtime_error("Playback underrun"); }
                alsa_ok(static_cast<int>(written));
                last_write = std::chrono::steady_clock::now();
                return written;
            };
            while (!stopping) {
                auto seek = seek_frame.exchange(-1);
                if (seek >= 0) {
                    transition_from = paused ? std::array<int32_t, CHANNELS>{} : last_sample;
                    transition_left = transition_length = transition_ms.load() * rate / 1000;
                    reader_stop = true; reader.join(); ring->reset();
                    // Keep the USB clock running. Rapid drop/prepare cycles can
                    // strand XR18 playback with a full buffer and no hardware
                    // progress. Replace disk read-ahead; the existing hardware
                    // buffer (100 ms maximum) drains into the new section.
                    frames = std::min<uint64_t>(seek, total);
                    launch_reader(frames);
                    prefilling = true;
                }
                if (paused) {
                    // Silence preserves the running USB stream while timeline
                    // position stays fixed. Resume never restarts the device.
                    if (pcm->handle) write_audio(silence.data(), PERIOD);
                    else std::this_thread::sleep_for(10ms);
                    for (auto& peak : peaks) peak = 0;
                    continue;
                }
                // Give the disk reader a head start before ALSA starts consuming.
                // Short takes may finish filling before reaching this threshold.
                if (prefilling && ring->queued() < 16 && !reader_done) {
                    std::this_thread::sleep_for(1ms); continue;
                }
                prefilling = false;
                auto block = ring->read();
                if (!block) {
                    if (reader_done) break;
                    std::this_thread::sleep_for(1ms); continue;
                }
                size_t offset = 0;
                if (audition) live_mix.process(block->data.data(), block->frames, rate);
                if (transition_left) {
                    for (size_t i = 0; i < block->frames && transition_left; ++i, --transition_left) {
                        double gain = 1.0 - double(transition_left) / transition_length;
                        for (size_t c = 0; c < CHANNELS; ++c)
                            block->data[i*CHANNELS+c] = transition_sample(transition_from[c], block->data[i*CHANNELS+c], gain);
                    }
                }
                while (offset < block->frames && !stopping && !paused && seek_frame < 0) {
                    long count;
                    if (simulate) {
                        count = block->frames - offset;
                        std::this_thread::sleep_for(std::chrono::microseconds(count * 1000000 / rate));
                    } else {
                        count = write_audio(block->data.data() + offset*CHANNELS, block->frames-offset);
                        if (!count) continue;
                    }
                    offset += count;
                    std::copy_n(block->data.data() + (offset-1)*CHANNELS, CHANNELS, last_sample.begin());
                    frames = block->position + offset;
                }
                meter(block->data.data(), block->frames);
                if (paused && offset < block->frames) {
                    int64_t expected = -1;
                    seek_frame.compare_exchange_strong(expected, frames.load());
                }
                ring->pop();
            }
            if (!stopping && pcm->handle) {
                snd_pcm_nonblock(pcm->handle, 0);
                alsa_ok(snd_pcm_drain(pcm->handle));
            }
        } catch (const std::exception& e) { failure(e.what()); }
        reader_stop = true;
        if (reader.joinable()) reader.join();
        finished();
    }
public:
    Engine(std::string name, bool fake, uint64_t fail) : device(std::move(name)), simulate(fake), fail_after(fail) {}
    ~Engine() { stop(); }
    void stop() { stopping = true; if (worker.joinable()) worker.join(); finished(); }
    json status() {
        std::lock_guard<std::mutex> guard(mutex);
        json meters = json::array(); for (auto& peak : peaks) meters.push_back(peak.load());
        json holds = json::array(), clips = json::array();
        json mix_peaks = json::array();
        for (auto& peak : live_mix.peaks) mix_peaks.push_back(peak.load());
        for (auto& peak : held_peaks) holds.push_back(peak.load());
        for (auto& c : clipped_samples) clips.push_back(c.load());
        return {{"ok", true}, {"mode", mode}, {"error", error}, {"frames", frames.load()},
                {"seconds", double(frames.load()) / rate}, {"sample_rate", rate}, {"xruns", xruns.load()},
                {"meters", meters}, {"mix_meters", mix_peaks}, {"audition", audition},
                {"gain_reduction_db", audition ? live_mix.reduction.load() : 0},
                {"peak_hold", holds}, {"clipped_samples", clips}, {"transition_ms", transition_ms.load()}, {"simulated", simulate}};
    }
    json command(const json& cmd) {
        std::string action = cmd.at("command");
        if (action == "status") return status();
        if (action == "mix-update") {
            auto state = status();
            require(audition && (state["mode"] == "playing" || state["mode"] == "paused"), "No mix audition is active");
            live_mix.publish(mix_coefficients(cmd.at("mix")));
            return status();
        }
        if (action == "clear-meters") {
            for (auto& p : held_peaks) p = 0;
            for (auto& c : clipped_samples) c = 0;
            return status();
        }
        if (action == "transition") {
            double value = cmd.at("milliseconds");
            require(std::isfinite(value) && value >= 0 && value <= 20, "Transition fade must be 0-20 ms");
            transition_ms = value;
            return status();
        }
        if (action == "stop") { stop(); return status(); }
        if (action == "loop") {
            auto state = status();
            require(state["mode"] == "playing" || state["mode"] == "paused", "Nothing is playing");
            double a = cmd.value("start", 0.0), b = cmd.value("end", 0.0);
            bool enabled = cmd.value("enabled", false);
            require(std::isfinite(a) && std::isfinite(b) && a >= 0 && b >= 0 && b <= double(play_total)/rate && (!enabled || b-a >= .05), "Invalid loop range");
            // Publish the range and its jump together. A section switch must not
            // require a second seek command (and a second disk/ALSA refill).
            {
                std::lock_guard<std::mutex> guard(mutex);
                loop_start = a*rate; loop_end = b*rate; loop_enabled = enabled;
                const auto position = frames.load();
                seek_frame = enabled && (cmd.value("restart", false) || position < loop_start || position >= loop_end)
                    ? loop_start : position;
            }
            return status();
        }
        if (action == "pause" || action == "resume") {
            auto state = status();
            require(state["mode"] == "playing" || state["mode"] == "paused", "Nothing is playing");
            paused = action == "pause";
            { std::lock_guard<std::mutex> guard(mutex); mode = paused ? "paused" : "playing"; }
            return status();
        }
        if (action == "seek") {
            auto state = status();
            require(state["mode"] == "playing" || state["mode"] == "paused", "Nothing is playing");
            double seconds = cmd.at("seconds");
            require(std::isfinite(seconds) && seconds >= 0 && seconds < 1e9, "Invalid seek position");
            seek_frame = static_cast<int64_t>(seconds * rate); return status();
        }
        int requested = cmd.value("rate", 48000);
        require(requested == 44100 || requested == 48000, "Only 44.1 and 48 kHz are supported");
        require(status()["mode"] == "idle", "Audio engine is busy");
        if (action == "probe") {
            Pcm pcm(device, cmd.value("direction", "capture") == "capture", requested, simulate);
            return {{"ok", true}, {"sample_rate", requested}, {"channels", CHANNELS}, {"simulated", simulate}};
        }
        require(action == "monitor" || action == "record" || action == "play", "Unknown engine command");
        stop(); // Join any completed worker before reopening the hardware device.
        auto pcm = std::make_unique<Pcm>(device, action != "play", requested, simulate);
        if (action == "play") {
            json tracks = cmd.at("tracks");
            const bool next_audition = cmd.contains("mix");
            MixCoefficients coefficients;
            if (next_audition) coefficients = mix_coefficients(cmd.at("mix"));
            require(tracks.is_array() && !tracks.empty() && tracks.size() <= CHANNELS, "Invalid playback tracks");
            std::array<bool, CHANNELS> used{};
            uint64_t total = cmd.at("frames");
            for (auto& track : tracks) {
                Sound file(track.at("path").get<std::string>(), SFM_READ);
                require(file.info.samplerate == requested && file.info.frames == static_cast<sf_count_t>(total) &&
                        file.info.channels == static_cast<int>(track.at("outputs").size()), "Invalid playback file");
                for (int output : track.at("outputs")) {
                    require(output >= 1 && output <= 18 && !used[output-1], "Invalid or duplicate playback output");
                    used[output-1] = true;
                }
            }
            if (next_audition) {
                size_t count = 0;
                for (bool output : used) if (output) ++count;
                require(cmd.at("mix").at("channels").size() == count, "Mix must contain every playback input");
                for (auto& channel : cmd.at("mix").at("channels"))
                    require(used[channel.at("input").get<int>()-1], "Mix input is not recorded");
            }
            double start = cmd.value("seconds", 0.0);
            auto loop = cmd.value("loop", json::object());
            double a = loop.value("start", 0.0), b = loop.value("end", double(total)/requested);
            bool enabled = loop.value("enabled", false);
            require(std::isfinite(start) && start >= 0 && start < double(total)/requested, "Invalid start position");
            require(std::isfinite(a) && std::isfinite(b) && a >= 0 && b >= 0 && b <= double(total)/requested && (!enabled || b-a >= .05), "Invalid loop range");
            double fade = cmd.value("transition_ms", 0.0);
            require(std::isfinite(fade) && fade >= 0 && fade <= 20, "Invalid transition fade");
            reset("playing", requested);
            audition = next_audition;
            if (audition) live_mix.reset(coefficients);
            transition_ms = fade;
            play_total = total; loop_start = a*rate; loop_end = b*rate; loop_enabled = enabled;
            frames = enabled && start >= b ? loop_start : static_cast<uint64_t>(start*requested);
            worker = std::thread(&Engine::playback, this, std::move(pcm), tracks, total);
        } else {
            std::vector<int> channels;
            json filenames = json::object();
            fs::path directory;
            if (action == "record") {
                directory = cmd.at("directory").get<std::string>();
                require(fs::is_directory(directory), "Recording directory is absent");
                std::array<bool, CHANNELS> used{};
                for (auto& channel : cmd.at("channels")) {
                    int c = channel.at("input");
                    require(c >= 1 && c <= 18 && !used[c-1], "Invalid recording channel");
                    used[c-1] = true; channels.push_back(c);
                    if (channel.contains("filename")) filenames[std::to_string(c)] = channel.at("filename");
                    audio_name(c, filenames);
                }
                require(!channels.empty(), "Select at least one channel");
            }
            reset(action == "record" ? "recording" : "monitoring", requested);
            audition = false;
            worker = std::thread(&Engine::capture, this, std::move(pcm), channels, directory, filenames, cmd.value("reserve_bytes", uint64_t(0)));
        }
        return status();
    }
};

void render(const fs::path& job_path) {
    std::ifstream stream(job_path); json job; stream >> job;
    int rate = job.at("rate"); uint64_t total = job.at("frames");
    auto mix = job.at("mix");
    auto coefficients = mix_coefficients(mix);
    struct Track { std::unique_ptr<Sound> file; double left, right; };
    std::vector<Track> tracks;
    for (auto& c : mix["channels"]) {
        int input = c.at("input");
        auto name = audio_name(input, job.value("files", json::object()));
        auto file = std::make_unique<Sound>(fs::path(job.at("directory").get<std::string>()) / name, SFM_READ);
        require(file->info.channels == 1 && file->info.samplerate == rate && static_cast<uint64_t>(file->info.frames) == total, "Invalid render input");
        tracks.push_back({std::move(file), coefficients.left[input-1], coefficients.right[input-1]});
    }
    fs::path output = job.at("output").get<std::string>();
    fs::path temporary = output.string() + ".float.wav";
    double peak = 0;
    {
        Sound intermediate(temporary, SFM_WRITE, 2, rate, SF_FORMAT_RF64 | SF_FORMAT_FLOAT);
        std::array<float, PERIOD> mono{};
        std::array<float, PERIOD*2> stereo{};
        for (uint64_t position = 0; position < total; ) {
            size_t count = std::min<uint64_t>(PERIOD, total-position);
            stereo.fill(0);
            for (auto& track : tracks) {
                require(sf_readf_float(track.file->file, mono.data(), count) == static_cast<sf_count_t>(count), "Render read failed");
                for (size_t i = 0; i < count; ++i) {
                    stereo[2*i] += mono[i]*track.left;
                    stereo[2*i+1] += mono[i]*track.right;
                }
            }
            for (size_t i = 0; i < count*2; ++i) peak = std::max(peak, std::abs(double(stereo[i])));
            require(sf_writef_float(intermediate.file, stereo.data(), count) == static_cast<sf_count_t>(count), "Render write failed");
            position += count;
        }
        intermediate.sync(); intermediate.close();
    }
    double attenuation = peak > 0.999 ? 0.999 / peak : 1;
    {
        Sound intermediate(temporary, SFM_READ);
        Sound result(output, SFM_WRITE, 2, rate);
        std::array<float, PERIOD*2> data{};
        sf_count_t count;
        while ((count = sf_readf_float(intermediate.file, data.data(), PERIOD)) > 0) {
            for (sf_count_t i = 0; i < count*2; ++i) data[i] *= attenuation;
            require(sf_writef_float(result.file, data.data(), count) == count, "Stereo master write failed");
        }
        require(sf_error(intermediate.file) == SF_ERR_NO_ERROR, "Stereo intermediate read failed");
        result.sync(); result.close();
    }
    fs::remove(temporary);
    std::cout << json({{"attenuation_db", 20*std::log10(attenuation)}, {"frames", total}, {"sample_rate", rate}}).dump() << '\n';
}

void waveform(const fs::path& job_path) {
    std::ifstream stream(job_path); json job; stream >> job;
    json result = {{"channels", json::array()}};
    constexpr uint64_t bins = 1600;
    for (auto& track : job.at("tracks")) {
        Sound file(track.at("path").get<std::string>(), SFM_READ);
        require(file.info.channels == 1 && file.info.frames > 0, "Invalid waveform input");
        uint64_t total = file.info.frames, width = (total + bins - 1) / bins;
        std::vector<float> peaks((total + width - 1) / width, 0);
        std::array<float, 4096> buffer{};
        uint64_t position = 0;
        sf_count_t count;
        while ((count = sf_readf_float(file.file, buffer.data(), buffer.size())) > 0) {
            for (sf_count_t i = 0; i < count; ++i) {
                auto& peak = peaks[(position+i)/width];
                peak = std::max(peak, std::abs(buffer[i]));
            }
            position += count;
        }
        require(position == total && sf_error(file.file) == SF_ERR_NO_ERROR, "Waveform read failed");
        result["channels"].push_back({{"input", track.at("input")}, {"peaks", peaks}});
    }
    std::cout << result.dump() << '\n';
}

int main(int argc, char** argv) {
    try {
        if (argc == 3 && std::string(argv[1]) == "--render") { [[maybe_unused]] int priority = nice(10); render(argv[2]); return 0; }
        if (argc == 3 && std::string(argv[1]) == "--waveform") { [[maybe_unused]] int priority = nice(10); waveform(argv[2]); return 0; }
        std::string socket_path = "/run/xr18-studio/engine.sock", device = "hw:CARD=XR18,DEV=0";
        bool simulate = false; uint64_t fail_after = 0;
        for (int i = 1; i < argc; ++i) {
            std::string arg = argv[i];
            if (arg == "--simulate") simulate = true;
            else if (arg == "--socket" && i+1 < argc) socket_path = argv[++i];
            else if (arg == "--device" && i+1 < argc) device = argv[++i];
            else if (arg == "--fail-after-frames" && i+1 < argc) fail_after = std::stoull(argv[++i]);
            else throw std::runtime_error("Usage: xr18-engine [--socket PATH] [--device ALSA_NAME] [--simulate] [--fail-after-frames N] | --render JOB.json");
        }
        signal(SIGINT, signal_handler); signal(SIGTERM, signal_handler); signal(SIGPIPE, SIG_IGN);
        int lock = open((socket_path+".lock").c_str(), O_CREAT | O_RDWR, 0600);
        require(lock >= 0 && flock(lock, LOCK_EX | LOCK_NB) == 0, "Another audio engine owns this socket");
        int server = socket(AF_UNIX, SOCK_STREAM, 0);
        require(server >= 0, "Cannot create engine socket");
        sockaddr_un address{}; address.sun_family = AF_UNIX;
        require(socket_path.size() < sizeof(address.sun_path), "Socket path too long");
        std::strcpy(address.sun_path, socket_path.c_str());
        unlink(socket_path.c_str());
        require(bind(server, reinterpret_cast<sockaddr*>(&address), sizeof address) == 0, "Cannot bind engine socket");
        chmod(socket_path.c_str(), 0600);
        require(listen(server, 16) == 0, "Cannot listen on engine socket");
        Engine engine(device, simulate, fail_after);
        while (!exiting) {
            pollfd ready{server, POLLIN, 0};
            if (poll(&ready, 1, 200) <= 0) continue;
            int client = accept(server, nullptr, nullptr);
            if (client < 0) continue;
            timeval timeout{3, 0};
            setsockopt(client, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof timeout);
            setsockopt(client, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof timeout);
            std::string line; char buffer[4096]; json reply;
            try {
                while (line.find('\n') == std::string::npos && line.size() < 65536) {
                    auto size = recv(client, buffer, sizeof buffer, 0);
                    require(size > 0, "Incomplete engine request"); line.append(buffer, size);
                }
                require(line.size() < 65536, "Request too large");
                reply = engine.command(json::parse(line));
            } catch (const std::exception& e) { reply = {{"ok", false}, {"error", e.what()}}; }
            auto response = reply.dump() + "\n";
            size_t offset = 0;
            while (offset < response.size()) {
                auto sent = send(client, response.data()+offset, response.size()-offset, MSG_NOSIGNAL);
                if (sent <= 0) break;
                offset += sent;
            }
            close(client);
        }
        engine.stop(); close(server); unlink(socket_path.c_str()); close(lock);
    } catch (const std::exception& e) { std::cerr << e.what() << '\n'; return 1; }
    return 0;
}
