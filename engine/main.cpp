#include <alsa/asoundlib.h>
#include <sndfile.h>
#include <nlohmann/json.hpp>
#include <sys/socket.h>
#include <sys/un.h>
#include <sys/file.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <sys/prctl.h>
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
#include <map>
#include <mutex>
#include <regex>
#include <stdexcept>
#include <thread>
#include <vector>
#include "transitions.h"
#include "mix.h"
#include "song_timeline.h"
#include "reference_timeline.h"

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

struct Block { std::array<int32_t, PERIOD * CHANNELS> data{};
    std::array<float, PERIOD * 12> reference{}; size_t frames = 0; uint64_t position = 0; };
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
    // Retain the writer's identity in the final joined Stop response.
    std::string capture_generation;
    std::thread worker;
    std::thread song_capture_worker;
    std::atomic<bool> song_recording{false};
    std::atomic<bool> capture_ready{false};
    std::atomic<uint64_t> recorded_frames{0};
    std::atomic<uint64_t> captured_frames{0}, capture_stop_frame{0};
    std::atomic<bool> song_ending{false}, song_auto_finished{false};
    bool song_preview = false;
    std::atomic<bool> stopping{false}, paused{false};
    std::atomic<int64_t> seek_frame{-1};
    std::atomic<bool> reference_playback{false}, reference_pending{false};
    std::atomic<uint64_t> reference_frame{0}, reference_epoch{0}, reference_request_epoch{0};
    std::chrono::steady_clock::time_point reference_position_at;
    std::atomic<uint64_t> frames{0}, xruns{0};
    std::atomic<size_t> capture_queue_high_water{0};
    std::atomic<double> capture_sync_max_ms{0};
    uint64_t play_end = 0, loop_start = 0, loop_end = 0;
    bool loop_enabled = false;
    std::array<std::atomic<float>, CHANNELS> peaks{};
    std::array<std::atomic<float>, CHANNELS> held_peaks{};
    std::array<std::atomic<uint64_t>, CHANNELS> clipped_samples{};
    std::atomic<double> transition_ms{0};
    int rate = 48000;
    bool audition = false;
    LiveMix live_mix;
    ReferenceTimeline reference_timeline;
    bool reference_live=false;
    ReferenceTimeline::Settings reference_settings(const json& value) {
        ReferenceTimeline::Settings s;
        s.offset=value.at("offset_seconds");s.scale=value.at("tempo_scale");
        s.reference=value.at("reference_gain");s.click=value.at("click_gain");s.voice=value.at("voice_gain");s.route=value.at("route");
        s.stem_mode=value.value("stem_mode",false);
        if(value.contains("stem_gains")) {
            require(value.at("stem_gains").is_array()&&value.at("stem_gains").size()==5,"Invalid stem gains");
            for(size_t i=0;i<5;++i) {s.stems[i]=value.at("stem_gains")[i];
                require(std::isfinite(s.stems[i])&&s.stems[i]>=0&&s.stems[i]<=1,"Invalid stem gain");}
        }
        require(std::isfinite(s.offset)&&std::abs(s.offset)<=120&&std::isfinite(s.scale)&&s.scale>=.5&&s.scale<=2,"Invalid reference alignment");
        for(double g:{s.reference,s.click,s.voice})require(std::isfinite(g)&&g>=0&&g<=1,"Invalid reference level");
        require(s.route>=0&&s.route<=2,"Invalid reference output");return s;
    }
    json song_position = nullptr;
    json song_planned = json::array();
    std::chrono::steady_clock::time_point song_position_at;
    bool song_clock_ready = false;
    std::string song_run;
    std::atomic<int> song_delta{0};
    std::atomic<double> song_click_gain{0}, song_voice_gain{0};
    std::atomic<int> song_jump{-1};
    std::atomic<bool> song_jump_pending{false};
    int song_section_count = 0;
    using SpeechClips = std::map<std::string, std::vector<float>>;

    void failure(const std::string& message) {
        std::lock_guard<std::mutex> guard(mutex);
        if (error.empty()) error = message;
    }
    void finished() { std::lock_guard<std::mutex> guard(mutex); mode = "idle"; for (auto& p : peaks) p = 0; }
    void reset(const std::string& next, int new_rate, const fs::path& recording_directory = {}) {
        stop();
        {
            std::lock_guard<std::mutex> guard(mutex);
            error.clear(); mode = next; song_position = nullptr; song_run.clear();
            capture_generation = recording_directory.filename().string();
        }
        rate = new_rate; frames = 0; xruns = 0; stopping = false; paused = false; seek_frame = -1;
        reference_playback=false; reference_pending=false; reference_frame=0; reference_epoch=0; reference_request_epoch=0;
        song_recording = false; recorded_frames = 0; song_preview = false; capture_ready = false;
        captured_frames=0; capture_stop_frame=0; song_ending=false; song_auto_finished=false;
        song_jump=-1; song_jump_pending=false; song_section_count=0;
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
    void capture(std::unique_ptr<Pcm> pcm, std::vector<int> channels, fs::path directory, json filenames, uint64_t reserve, bool with_song = false) {
        capture_queue_high_water = 0;
        capture_sync_max_ms = 0;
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
                            auto& written_frames = with_song ? recorded_frames : frames;
                            written_frames += block->frames;
                            ring->pop();
                            if (with_song) capture_ready.store(true, std::memory_order_release);
                            if (written_frames.load() - checkpoint >= static_cast<uint64_t>(rate)) {
                                const auto sync_start = std::chrono::steady_clock::now();
                                for (auto& file : files) file->sync();
                                capture_sync_max_ms = std::max(capture_sync_max_ms.load(),
                                    std::chrono::duration<double, std::milli>(std::chrono::steady_clock::now()-sync_start).count());
                                struct statvfs space{};
                                require(statvfs(directory.c_str(), &space) == 0, "Recording drive disappeared");
                                require(uint64_t(space.f_bavail) * space.f_frsize > reserve, "Recording drive reached its free-space reserve");
                                checkpoint = written_frames;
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
                const auto end = with_song ? capture_stop_frame.load() : 0;
                if (end) {
                    if (captured >= end) break;
                    count = std::min<uint64_t>(count, end-captured);
                }
                captured += count;
                if (with_song) captured_frames = captured;
                meter(data.data(), count);
                if (fail_after && captured >= fail_after) throw std::runtime_error("Simulated device disconnection");
                if (files.empty()) { frames = captured; continue; }
                auto block = ring->write();
                require(block, "Disk queue full: take is incomplete");
                std::copy_n(data.data(), count * CHANNELS, block->data.data());
                block->frames = count;
                ring->push();
                capture_queue_high_water = std::max(capture_queue_high_water.load(), ring->queued());
                if (end && captured >= end) break;
            }
            done = true;
            if (writer.joinable()) writer.join();
        } catch (const std::exception& e) {
            failure(e.what()); done = true;
            if (writer.joinable()) writer.join();
        }
        if (with_song) {
            const auto end=capture_stop_frame.load();
            if (end && captured_frames>=end && !writer_failed) song_auto_finished=true;
            stopping = true;
        }
        else finished();
    }
    void song_playback(std::unique_ptr<Pcm> pcm, SongTimeline clock, SpeechClips clips,
                       std::string route, int missing, bool stop_at_end, int tail_seconds) {
        try {
            std::array<int32_t, PERIOD * CHANNELS> data{};
            uint64_t generated = 0, submitted = 0, click_start = 0;
            const std::vector<float>* voice = nullptr;
            size_t voice_index = 0;
            int omitted = missing;
            auto last_write = std::chrono::steady_clock::now();
            bool preview_done = false;
            uint64_t end_frame = UINT64_MAX;
            uint64_t jump_frame = UINT64_MAX;
            uint64_t forecast_frame = UINT64_MAX;
            int forecast_delta = 0;
            bool auto_done = false;
            auto beat = [&] {
                const auto& event = clock.current;
                if (stop_at_end && event.phase=="completed") {
                    if (end_frame==UINT64_MAX) end_frame=generated;
                    voice=nullptr; voice_index=0;
                    return;
                }
                click_start = generated;
                if (event.beat == 1) {
                    voice = nullptr; voice_index = 0;
                }
                std::string phrase = event.beat==1 ? event.phrase : "";
                if (phrase.empty() || (voice && voice_index < voice->size())) return;
                auto found = clips.find(phrase);
                if (found == clips.end()) return;
                const double remaining = event.beat_frames*(event.pulses-event.beat+1);
                if (found->second.size() > remaining) { ++omitted; return; }
                voice = &found->second; voice_index = 0;
            };
            beat();
            while (!stopping && !preview_done && !auto_done) {
                const int destination = song_jump.exchange(-1);
                if (destination >= 0) {
                    clock.jump(destination, generated, song_delta.exchange(0));
                    jump_frame = generated;
                    end_frame = UINT64_MAX;
                    beat();
                }
                data.fill(0);
                const double click_volume = song_click_gain.load(), voice_volume = song_voice_gain.load();
                for (size_t i=0; i<PERIOD; ++i, ++generated) {
                    if (generated == clock.next_frame()) {
                        clock.advance(clock.next_is_bar() ? song_delta.exchange(0) : 0); beat();
                        if (clock.preview && clock.current.phase != "count-in") { preview_done=true; break; }
                    }
                    const double elapsed = double(generated-click_start)/rate;
                    double sample = end_frame==UINT64_MAX && elapsed < .018 ? .35*click_volume*std::sin(2*PI*(clock.current.beat==1 ? 1760 : 880)*elapsed)*std::exp(-elapsed*240) : 0;
                    if (voice && voice_index < voice->size()) sample += .65*voice_volume*(*voice)[voice_index++];
                    const int32_t value = static_cast<int32_t>(std::clamp(sample,-.999,.999)*2147483647.0);
                    if (route != "right") data[i*CHANNELS+16] = value;
                    if (route != "left") data[i*CHANNELS+17] = value;
                }
                size_t offset = 0;
                while (offset<PERIOD && !stopping) {
                    long written;
                    if (simulate) {
                        written = PERIOD-offset;
                        std::this_thread::sleep_for(std::chrono::microseconds(written*1000000/rate));
                    } else {
                        written = pcm->write(data.data()+offset*CHANNELS,PERIOD-offset);
                        if (written == -EAGAIN || written == 0) {
                            require(std::chrono::steady_clock::now()-last_write < 2s,"Song output stopped accepting audio");
                            alsa_ok(snd_pcm_wait(pcm->handle,20)); continue;
                        }
                        if (written == -EPIPE) { ++xruns; throw std::runtime_error("Song playback underrun; restart the song"); }
                        alsa_ok(static_cast<int>(written));
                    }
                    last_write = std::chrono::steady_clock::now();
                    offset += written; submitted += written;
                    snd_pcm_sframes_t delay = 0;
                    if (pcm->handle) alsa_ok(snd_pcm_delay(pcm->handle,&delay));
                    uint64_t audible = submitted-std::min<uint64_t>(submitted,std::max<snd_pcm_sframes_t>(0,delay));
                    frames = audible;
                    auto position = clock.position(audible);
                    position["omitted_cues"] = omitted;
                    const uint64_t audible_beat = position["beat_frame"];
                    const int pending_delta = song_delta.load();
                    json forecast;
                    if (audible_beat != forecast_frame || pending_delta != forecast_delta || jump_frame != UINT64_MAX) {
                        forecast_frame = audible_beat;
                        forecast_delta = pending_delta;
                        forecast = clock.next_beats(audible, pending_delta, 4);
                    }
                    { std::lock_guard<std::mutex> guard(mutex);
                      song_position = std::move(position);
                      if (!forecast.is_null()) song_planned = std::move(forecast);
                      song_position_at = std::chrono::steady_clock::now();
                      song_clock_ready = true;
                      if (audible >= jump_frame) {
                          song_jump_pending = false;
                          jump_frame = UINT64_MAX;
                      } }
                    if (audible>=end_frame && !song_jump_pending && !song_ending.exchange(true)) {
                        if (song_recording) {
                            // Capture owns the tail deadline. Keep one input period
                            // of margin so the final audible beat cannot be cut off.
                            capture_stop_frame = captured_frames.load()+uint64_t(tail_seconds)*rate+PERIOD;
                        } else {
                            song_auto_finished=true; auto_done=true;
                        }
                    }
                }
                if (!song_recording) meter(data.data(), PERIOD);
            }
            if (pcm->handle) {
                if (preview_done && !stopping) {
                    // Drain in short cancellable waits; Stop still cancels preview.
                    for (;;) {
                        int result=snd_pcm_drain(pcm->handle);
                        if (result != -EAGAIN || stopping) break;
                        std::this_thread::sleep_for(5ms);
                    }
                }
                snd_pcm_drop(pcm->handle);
            }
        } catch (const std::exception& e) { failure(e.what()); }
        if (song_recording) stopping = true;
        finished();
    }

    void playback(std::unique_ptr<Pcm> pcm, json tracks, uint64_t total, uint64_t finish, uint64_t padding) {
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
                                static_cast<uint64_t>(file->info.frames) == total - padding, "Playback tracks have mismatched formats or lengths");
                        auto mapping = track.at("outputs").get<std::vector<int>>();
                        for (auto& output : mapping) --output;
                        outputs.push_back(std::move(mapping));
                        files.push_back(std::move(file));
                    }
                    auto seek_sources = [&](uint64_t position) {
                        const auto source = static_cast<sf_count_t>(position > padding ? position - padding : 0);
                        for (auto& file : files) require(sf_seek(file->file, source, SEEK_SET) == source, "Playback seek failed");
                    };
                    seek_sources(start);
                    std::array<int32_t, PERIOD * CHANNELS> data{};
                    std::array<float, PERIOD * 2> stereo{};
                    const bool stem_sources = reference_live && reference_timeline.stem_sources;
                    for (uint64_t position = start; !reader_stop; ) {
                        uint64_t first, end; bool repeat;
                        { std::lock_guard<std::mutex> guard(mutex); first = loop_start; end = loop_end; repeat = loop_enabled; }
                        if (repeat && position >= end) {
                            position = first;
                            seek_sources(position);
                        }
                        if (position >= finish) break;
                        auto block = ring->write();
                        if (!block) { std::this_thread::sleep_for(1ms); continue; }
                        block->data.fill(0);
                        block->frames = std::min<uint64_t>(PERIOD, (repeat ? end : finish)-position);
                        block->position = position;
                        const size_t silence = position < padding ? std::min<uint64_t>(block->frames, padding - position) : 0;
                        const auto audio_frames = static_cast<sf_count_t>(block->frames - silence);
                        if (stem_sources && silence) std::fill_n(block->reference.begin(), silence * 12, 0.f);
                        for (size_t t = 0; audio_frames && t < files.size(); ++t) {
                            auto& file = files[t];
                            if (stem_sources) {
                                if (files.size() == 1) {
                                    require(sf_readf_float(file->file, block->reference.data() + silence * 12, audio_frames)
                                            == audio_frames, "Stem disk read failed");
                                } else {
                                    require(sf_readf_float(file->file, stereo.data(), audio_frames) == audio_frames, "Stem disk read failed");
                                    for (size_t i = 0; i < static_cast<size_t>(audio_frames); ++i) {
                                        block->reference[(i + silence) * 12 + t * 2] = stereo[i * 2];
                                        block->reference[(i + silence) * 12 + t * 2 + 1] = stereo[i * 2 + 1];
                                    }
                                }
                                continue;
                            }
                            require(sf_readf_int(file->file, data.data(), audio_frames) == audio_frames, "Playback disk read failed");
                            for (size_t i = 0; i < static_cast<size_t>(audio_frames); ++i)
                                for (int c = 0; c < file->info.channels; ++c) {
                                    block->data[(i + silence)*CHANNELS+outputs[t][c]] = data[i*file->info.channels+c];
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
            Block* block = nullptr;
            size_t offset = 0;
            int64_t pending_seek = -1;
            uint64_t pending_reference_epoch=0;
            bool output_started = false;
            uint64_t reference_base = frames.load();
            auto last_write = std::chrono::steady_clock::now();
            auto write_audio = [&](const int32_t* data, size_t count) {
                long written = pcm->write(data, count);
                if (written == -EAGAIN || written == 0) {
                    if (std::chrono::steady_clock::now() - last_write >= 2s) {
                        throw std::runtime_error(std::string("Playback device stopped accepting audio: ") +
                            snd_pcm_state_name(snd_pcm_state(pcm->handle)) +
                            ", available=" + std::to_string(snd_pcm_avail_update(pcm->handle)));
                    }
                    alsa_ok(snd_pcm_wait(pcm->handle, 20));
                    return 0L;
                }
                if (written == -EPIPE) { ++xruns; throw std::runtime_error("Playback underrun"); }
                alsa_ok(static_cast<int>(written));
                last_write = std::chrono::steady_clock::now();
                output_started = true;
                return written;
            };
            auto keep_clock = [&] {
                if (pcm->handle) write_audio(silence.data(), PERIOD);
                else std::this_thread::sleep_for(1ms);
            };
            while (!stopping) {
                int64_t seek;
                { std::lock_guard<std::mutex> guard(mutex);
                  seek=seek_frame.exchange(-1);
                  if (seek>=0) pending_reference_epoch=reference_request_epoch.load(); }
                if (seek >= 0) {
                    if (reference_playback && pcm->handle) {
                        // Repeated drop/prepare leaves the XR18 USB endpoint
                        // RUNNING with no writable frames after a reference reset.
                        // Release the endpoint before reopening at the frozen cursor.
                        pcm.reset();
                        pcm = std::make_unique<Pcm>(device, false, rate, simulate);
                        last_write=std::chrono::steady_clock::now();
                        output_started=false;
                    }
                    pending_seek = std::min<uint64_t>(seek, finish);
                    reader_stop = true;
                }
                if (pending_seek >= 0) {
                    // Disk close/open/seek must never block the USB writer.
                    // Keep sending silence until the old reader has exited.
                    if (!reader_done) { keep_clock(); continue; }
                    transition_from = paused ? std::array<int32_t, CHANNELS>{} : last_sample;
                    transition_left = transition_length = transition_ms.load() * rate / 1000;
                    reader.join(); ring->reset(); block = nullptr; offset = 0;
                    frames = pending_seek;
                    if (reference_playback) {
                        reference_base=frames.load(); reference_frame=reference_base;
                        reference_epoch=pending_reference_epoch;
                        if (paused) reference_pending=false;
                    }
                    pending_seek = -1;
                    launch_reader(frames);
                    prefilling = true;
                }
                if (paused) {
                    // Silence preserves the USB stream while the timeline is frozen.
                    if (pcm->handle) write_audio(silence.data(), PERIOD);
                    else std::this_thread::sleep_for(10ms);
                    for (auto& peak : peaks) peak = 0;
                    continue;
                }
                // Give the disk reader a head start before ALSA starts consuming.
                // Short takes may finish filling before reaching this threshold.
                if (prefilling && ring->queued() < 16 && !reader_done) {
                    if (output_started) keep_clock();
                    else std::this_thread::sleep_for(1ms);
                    continue;
                }
                prefilling = false;
                if (!block) {
                    block = ring->read();
                    offset = 0;
                    if (block && reference_playback && block->position < frames.load())
                        reference_base = block->position;
                    if (block && audition) live_mix.process(block->data.data(), block->frames, rate);
                    if (block && reference_live) reference_timeline.process(block->data.data(),block->frames,block->position,rate,
                        reference_timeline.stem_sources?block->reference.data():nullptr);
                    if (block && transition_left) {
                        for (size_t i = 0; i < block->frames && transition_left; ++i, --transition_left) {
                            double gain = 1.0 - double(transition_left) / transition_length;
                            for (size_t c = 0; c < CHANNELS; ++c)
                                block->data[i*CHANNELS+c] = transition_sample(transition_from[c], block->data[i*CHANNELS+c], gain);
                        }
                    }
                }
                if (!block) {
                    if (reader_done) break;
                    std::this_thread::sleep_for(1ms); continue;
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
                    if (reference_playback) {
                        snd_pcm_sframes_t delay=0;
                        if (pcm->handle) alsa_ok(snd_pcm_delay(pcm->handle,&delay));
                        auto submitted=frames.load();
                        {
                            std::lock_guard<std::mutex> guard(mutex);
                            reference_frame=std::max(reference_base,submitted-std::min<uint64_t>(submitted,std::max<snd_pcm_sframes_t>(0,delay)));
                            reference_position_at=std::chrono::steady_clock::now();
                        }
                        if (reference_timeline.isolated_count_in &&
                            reference_frame.load() >= static_cast<uint64_t>(std::llround(reference_timeline.count_in_end*rate))) {
                            reference_timeline.count_in_finished=true;
                        }
                        reference_pending=false;
                    }
                }
                // Pause retains the exact partially submitted block. Reopening
                // all files here can exceed the USB buffer and also reapply DSP.
                if (offset == block->frames) {
                    meter(block->data.data(), block->frames);
                    ring->pop(); block = nullptr; offset = 0;
                }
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
    void stop() {
        stopping = true;
        if (worker.joinable()) worker.join();
        if (song_capture_worker.joinable()) song_capture_worker.join();
        finished();
    }
    json status() {
        std::lock_guard<std::mutex> guard(mutex);
        json meters = json::array(); for (auto& peak : peaks) meters.push_back(peak.load());
        json holds = json::array(), clips = json::array();
        json mix_peaks = json::array();
        for (auto& peak : live_mix.peaks) mix_peaks.push_back(peak.load());
        for (auto& peak : held_peaks) holds.push_back(peak.load());
        for (auto& c : clipped_samples) clips.push_back(c.load());
        const auto shown_frames = song_recording ? recorded_frames.load() : frames.load();
        const auto tail_end=capture_stop_frame.load(), captured=captured_frames.load();
        return {{"ok", true}, {"mode", mode}, {"error", error}, {"frames", shown_frames},
                {"reference_frame",reference_frame.load()}, {"reference_epoch",reference_epoch.load()},
                {"reference_position_age_ms", reference_playback && !paused ? std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-reference_position_at).count() : 0.},
                {"reference_playback",reference_playback.load()},{"reference_live",reference_live},
                {"song_audition_ranges",true}, {"reference_ranges",true}, {"reference_stems",true}, {"reference_direct_audio",true},
                {"reference_pending",reference_pending.load() || reference_request_epoch.load()!=reference_epoch.load()},
                {"seconds", double(shown_frames) / rate}, {"sample_rate", rate}, {"xruns", xruns.load()},
                {"capture_generation", capture_generation},
                {"capture_queue_high_water_blocks", capture_queue_high_water.load()},
                {"capture_queue_capacity_blocks", QUEUE},
                {"capture_sync_max_ms", capture_sync_max_ms.load()},
                // Keep the capture counter selected after Stop, but report
                // ownership only until the dispatcher has joined the worker.
                {"song_recording", song_recording.load() && song_capture_worker.joinable()},
                {"song_ending", song_ending.load()}, {"song_auto_finished", song_auto_finished.load()},
                {"record_tail_remaining_seconds", double(tail_end>captured ? tail_end-captured : 0)/rate},
                {"meters", meters}, {"mix_meters", mix_peaks}, {"audition", audition},
                {"gain_reduction_db", audition ? live_mix.reduction.load() : 0},
                {"peak_hold", holds}, {"clipped_samples", clips}, {"transition_ms", transition_ms.load()}, {"simulated", simulate},
                {"song_position", song_position}, {"song_planned", song_planned}, {"song_run_id", song_run}, {"song_pending_delta", song_delta.load()},
                {"song_jump_pending", song_jump_pending.load()},
                {"song_clock_ready", song_clock_ready},
                {"song_position_age_ms", song_clock_ready ? std::chrono::duration<double,std::milli>(std::chrono::steady_clock::now()-song_position_at).count() : 0.}};
    }
    json command(const json& cmd) {
        std::string action = cmd.at("command");
        if (action == "status") return status();
        if (action == "song-nudge") {
            std::lock_guard<std::mutex> guard(mutex);
            require((mode=="songs" || (mode=="recording" && song_recording)) && cmd.at("run_id")==song_run, "Stale song run");
            require(!song_ending, "The song has finished");
            int delta=cmd.at("delta"); require(delta==-1 || delta==1,"Use one BPM nudges");
            song_delta = std::clamp(song_delta.load()+delta,-270,270);
            return {{"ok",true},{"pending_delta",song_delta.load()},{"boundary","next bar"}};
        }
        if (action == "song-jump") {
            {
                std::lock_guard<std::mutex> guard(mutex);
                require(mode=="songs" && cmd.at("run_id")==song_run && !song_preview &&
                    !song_recording && !song_ending, "No navigable song run is active");
                const int destination = cmd.at("section");
                require(destination>=0 && destination<song_section_count, "Choose a section in the playing arrangement");
                require(!song_jump_pending, "Wait for the previous section jump");
                song_jump_pending = true;
                song_jump = destination;
            }
            return status();
        }
        if (action == "song-gains") {
            std::lock_guard<std::mutex> guard(mutex);
            require(mode=="songs" && cmd.at("run_id")==song_run && !song_preview && !song_ending,"No standalone song playback is active");
            double click=cmd.value("click",song_click_gain.load()), voice=cmd.value("voice",song_voice_gain.load());
            require(std::isfinite(click) && std::isfinite(voice) && click>=0 && click<=1 && voice>=0 && voice<=1,"Invalid song volumes");
            song_click_gain=click;
            song_voice_gain=voice;
            return {{"ok",true}};
        }
        if (action == "reference-update") {
            auto state=status();
            require(reference_live&&(state["mode"]=="playing"||state["mode"]=="paused"),"No live reference playback is active");
            reference_timeline.publish(reference_settings(cmd.at("settings")));return status();
        }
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
            require(std::isfinite(a) && std::isfinite(b) && a >= 0 && b >= 0 && b <= double(play_end)/rate && (!enabled || b-a >= .05), "Invalid loop range");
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
            { std::lock_guard<std::mutex> guard(mutex);
              bool was_paused = paused;
              paused = action == "pause";
              if (reference_playback && (paused || was_paused)) {
                  reference_pending=true; ++reference_request_epoch; seek_frame=reference_frame.load();
              }
              mode = paused ? "paused" : "playing"; }
            return status();
        }
        if (action == "seek") {
            auto state = status();
            require(state["mode"] == "playing" || state["mode"] == "paused", "Nothing is playing");
            double seconds = cmd.at("seconds");
            require(std::isfinite(seconds) && seconds >= 0 && seconds < 1e9, "Invalid seek position");
            { std::lock_guard<std::mutex> guard(mutex);
              if (reference_playback) { reference_pending=true; ++reference_request_epoch; }
              seek_frame = reference_playback ? static_cast<int64_t>(std::llround(seconds * rate))
                                              : static_cast<int64_t>(seconds * rate); }
            return status();
        }
        int requested = cmd.value("rate", 48000);
        require(requested == 44100 || requested == 48000, "Only 44.1 and 48 kHz are supported");
        if (action == "song-record") {
            auto state = status();
            require(state["mode"]=="songs" && cmd.at("run_id")==state["song_run_id"] && !song_preview &&
                !song_recording && !song_ending && !song_jump_pending, "No recordable song run is active");
            require(requested==rate, "Recording must use the song sample rate");
            std::vector<int> channels; json filenames=json::object();
            std::array<bool, CHANNELS> used{};
            for (const auto& channel : cmd.at("channels")) {
                int c=channel.at("input");
                require(c>=1 && c<=18 && !used[c-1], "Invalid recording channel");
                used[c-1]=true; channels.push_back(c);
                if (channel.contains("filename")) filenames[std::to_string(c)]=channel.at("filename");
                audio_name(c,filenames);
            }
            require(used[16] && used[17], "Click recording requires both tracks 17 and 18");
            fs::path directory=cmd.at("directory").get<std::string>();
            require(fs::is_directory(directory), "Recording directory is missing");
            auto input=std::make_unique<Pcm>(device,true,requested,simulate);
            recorded_frames=0; song_recording=true;
            for (auto& p : held_peaks) p=0;
            for (auto& c : clipped_samples) c=0;
            {
                std::lock_guard<std::mutex> guard(mutex);
                mode="recording"; capture_generation=directory.filename().string();
            }
            try {
                song_capture_worker=std::thread(&Engine::capture,this,std::move(input),channels,directory,filenames,cmd.value("reserve_bytes",uint64_t(0)),true);
            } catch (...) {
                song_recording=false;
                { std::lock_guard<std::mutex> guard(mutex); mode="songs"; capture_generation.clear(); }
                throw;
            }
            return status();
        }
        require(status()["mode"] == "idle", "Audio engine is busy");
        if (action == "song-start") {
            SongTimeline clock(cmd,requested);
            const bool stop_at_end=cmd.value("stop_at_end",false);
            require(cmd.value("record_tail_seconds",json(5)).is_number_integer(), "Recording tail must be whole seconds");
            const int tail_seconds=cmd.value("record_tail_seconds",5);
            require(tail_seconds>=0 && tail_seconds<=30, "Recording tail must be between 0 and 30 seconds");
            require(!stop_at_end || (clock.total>0 && !clock.capture && !clock.preview), "Auto stop requires a song arrangement");
            std::string run=cmd.at("run_id"), route=cmd.at("route");
            require(!run.empty() && run.size()<=80,"Invalid song run");
            require(route=="mono" || route=="left" || route=="right","Invalid song output routing");
            double click=cmd.at("click_volume"), voice=cmd.at("voice_volume");
            require(std::isfinite(click) && std::isfinite(voice) && click>=0 && click<=1 && voice>=0 && voice<=1,"Invalid song volumes");
            SpeechClips clips; int missing=0; size_t samples=0;
            require(cmd.at("clips").is_object() && cmd.at("clips").size()<=544,"Invalid speech preparation");
            for (const auto& entry : cmd.at("clips").items()) {
                try {
                    Sound file(entry.value().get<std::string>(),SFM_READ);
                    require(file.info.channels==1 && file.info.samplerate==requested && file.info.frames>0 && file.info.frames<=requested*30,"Invalid prepared speech");
                    require(samples+file.info.frames <= size_t(requested)*600,"Speech cache exceeds playback memory budget");
                    std::vector<float> audio(file.info.frames);
                    require(sf_readf_float(file.file,audio.data(),file.info.frames)==file.info.frames,"Cannot read prepared speech");
                    samples += audio.size(); clips.emplace(entry.key(),std::move(audio));
                } catch (const std::exception&) { ++missing; }
            }
            const bool recording = cmd.contains("recording");
            std::vector<int> channels; json filenames=json::object(); fs::path directory;
            uint64_t reserve=0;
            if (recording) {
                require(!clock.preview && !cmd.value("capture",false), "Cannot record a cue preview or rehearsal capture");
                const auto& spec=cmd.at("recording");
                std::array<bool, CHANNELS> used{};
                for (const auto& channel : spec.at("channels")) {
                    int c=channel.at("input");
                    require(c>=1 && c<=18 && !used[c-1], "Invalid recording channel");
                    used[c-1]=true; channels.push_back(c);
                    if (channel.contains("filename")) filenames[std::to_string(c)]=channel.at("filename");
                    audio_name(c,filenames);
                }
                require(used[16] && used[17], "Click recording requires both tracks 17 and 18");
                directory=spec.at("directory").get<std::string>();
                require(fs::is_directory(directory), "Recording directory is missing");
                reserve=spec.value("reserve_bytes",uint64_t(0));
            }
            stop();
            auto pcm=std::make_unique<Pcm>(device,false,requested,simulate);
            auto input=recording ? std::make_unique<Pcm>(device,true,requested,simulate) : nullptr;
            reset(recording ? "recording" : "songs", requested, directory); audition=false; song_delta=0;
            song_click_gain=click; song_voice_gain=voice;
            song_preview=clock.preview;
            song_section_count = int(clock.sections.size());
            { std::lock_guard<std::mutex> guard(mutex); song_run=run; song_position=clock.position(0); song_planned=json::array(); song_clock_ready=false; }
            try {
                if (recording) {
                    song_recording=true;
                    song_capture_worker=std::thread(&Engine::capture,this,std::move(input),channels,directory,filenames,reserve,true);
                    // Do not submit a single click sample until real capture has
                    // delivered frames and the writer has saved its first block.
                    const auto deadline=std::chrono::steady_clock::now()+3s;
                    while (!capture_ready.load(std::memory_order_acquire) && !stopping && std::chrono::steady_clock::now()<deadline)
                        std::this_thread::sleep_for(1ms);
                    const auto state=status();
                    const std::string problem=state["error"];
                    require(capture_ready && !stopping && problem.empty(), problem.empty() ? "Recording did not become ready; song was not started" : problem);
                }
                worker=std::thread(&Engine::song_playback,this,std::move(pcm),std::move(clock),std::move(clips),route,missing,stop_at_end,tail_seconds);
            } catch (...) { stop(); throw; }
            return status();
        }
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
            const auto padding = cmd.value("reference_padding_frames", uint64_t{0});
            require(total > padding && (!padding || (cmd.value("reference", false) && cmd.contains("reference_plan"))),
                    "Invalid reference padding");
            for (auto& track : tracks) {
                Sound file(track.at("path").get<std::string>(), SFM_READ);
                require(file.info.samplerate == requested && file.info.frames == static_cast<sf_count_t>(total - padding) &&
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
            double stop_at = cmd.value("end_seconds", double(total)/requested);
            auto loop = cmd.value("loop", json::object());
            double a = loop.value("start", 0.0), b = loop.value("end", stop_at);
            bool enabled = loop.value("enabled", false);
            require(std::isfinite(stop_at) && stop_at > 0 && stop_at <= double(total)/requested, "Invalid end position");
            const auto finish = static_cast<uint64_t>(std::llround(stop_at*requested));
            require(std::isfinite(start) && start >= 0 && start < stop_at &&
                    (!cmd.contains("end_seconds") || static_cast<uint64_t>(std::llround(start*requested)) < finish), "Invalid start position");
            require(std::isfinite(a) && std::isfinite(b) && a >= 0 && b >= 0 && b <= stop_at && (!enabled || b-a >= .05), "Invalid loop range");
            double fade = cmd.value("transition_ms", 0.0);
            require(std::isfinite(fade) && fade >= 0 && fade <= 20, "Invalid transition fade");
            reset("playing", requested);
            reference_live=cmd.contains("reference_plan");
            if(reference_live) {
                require(cmd.value("reference",false)&&!next_audition,"Invalid live reference mode");
                const auto& plan=cmd.at("reference_plan");
                reference_timeline.stem_sources=plan.value("stem_sources",false);
                if (reference_timeline.stem_sources) {
                    if (tracks.size() == 1) {
                        require(tracks[0].at("outputs") == json::array({1,2,3,4,5,6,7,8,9,10,11,12}), "Invalid stem source layout");
                    } else {
                        require(tracks.size() == 6, "Invalid stem source layout");
                        for (size_t index = 0; index < tracks.size(); ++index)
                            require(tracks[index].at("outputs") == json::array({index * 2 + 1, index * 2 + 2}), "Invalid stem source order");
                    }
                }
                require(plan.at("anchors").is_array()&&plan.at("anchors").size()>=2&&plan.at("anchors").size()<=20000,"Invalid reference anchors");
                reference_timeline.beats.clear();reference_timeline.downbeats.clear();reference_timeline.cues.clear();
                reference_timeline.duration=double(total)/requested;
                reference_timeline.count_in_start=reference_timeline.count_in_end=0;
                reference_timeline.isolated_count_in=false;
                reference_timeline.count_in_finished=false;
                if(plan.contains("count_in")) {
                    const auto& c=plan.at("count_in");
                    double start=c.at("start"),end=c.at("end"),interval=c.at("interval");int beats=c.at("beats");
                    require(std::isfinite(start)&&std::isfinite(end)&&std::isfinite(interval)&&start>=0&&end>start&&end<=double(total)/requested&&interval>0&&beats>0&&beats<=32,"Invalid reference count-in");
                    reference_timeline.count_in_start=start;reference_timeline.count_in_end=end;
                    reference_timeline.count_in_interval=interval;reference_timeline.count_in_beats=beats;
                    reference_timeline.isolated_count_in=c.value("isolated",false);
                }
                double previous=-1;
                for(const auto& anchor:plan.at("anchors")) {
                    double t=anchor.at("seconds");require(std::isfinite(t)&&t>previous&&t<double(total)/requested,"Invalid reference beat time");
                    reference_timeline.beats.push_back(t);reference_timeline.downbeats.push_back(anchor.at("beat").get<int>()==1);previous=t;
                }
                require(plan.at("cues").is_array()&&plan.at("cues").size()<=544,"Invalid reference speech");
                size_t samples=0;previous=-1;
                const auto initial_settings=reference_settings(cmd.at("reference_settings"));
                for(const auto& cue:plan.at("cues")) {
                    double start=cue.at("seconds"),end=cue.at("end_seconds");
                    const bool fixed=cue.value("fixed",false);
                    const double effective=fixed?start:reference_timeline.mapped(start,initial_settings);
                    require(std::isfinite(start)&&std::isfinite(end)&&start>=0&&effective>previous&&end>start&&end<=double(total)/requested,"Invalid reference cue time");
                    Sound file(cue.at("path").get<std::string>(),SFM_READ);
                    require(file.info.channels==1&&file.info.samplerate==requested&&file.info.frames>0&&file.info.frames<=requested*30,"Invalid reference speech format");
                    samples+=file.info.frames;require(samples<=size_t(requested)*600,"Reference speech exceeds memory limit");
                    std::vector<float> audio(file.info.frames);
                    require(sf_readf_float(file.file,audio.data(),file.info.frames)==file.info.frames,"Cannot load reference speech");
                    reference_timeline.cues.push_back({start,end,std::move(audio),fixed});previous=effective;
                }
                reference_timeline.reset(reference_settings(cmd.at("reference_settings")));
            }
            reference_playback=cmd.value("reference",false);
            const uint64_t first_frame = reference_playback
                ? std::min(total-1, static_cast<uint64_t>(std::llround(start*requested)))
                : static_cast<uint64_t>(start*requested);
            reference_frame=first_frame; reference_epoch=0; reference_pending=false;
            audition = next_audition;
            if (audition) live_mix.reset(coefficients);
            transition_ms = fade;
            play_end = finish; loop_start = a*rate; loop_end = b*rate; loop_enabled = enabled;
            frames = enabled && start >= b ? loop_start : first_frame;
            worker = std::thread(&Engine::playback, this, std::move(pcm), tracks, total, finish, padding);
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
            reset(action == "record" ? "recording" : "monitoring", requested, directory);
            audition = false;
            worker = std::thread(&Engine::capture, this, std::move(pcm), channels, directory, filenames, cmd.value("reserve_bytes", uint64_t(0)), false);
        }
        return status();
    }
};

#include "print_main_lr.h"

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
        if (argc == 3 && std::string(argv[1]) == "--print-main-lr") {
            signal(SIGINT,signal_handler); signal(SIGTERM,signal_handler); signal(SIGPIPE,SIG_IGN);
            const auto owner=getppid();
            require(prctl(PR_SET_PDEATHSIG,SIGTERM)==0 && getppid()==owner,"Export owner disconnected");
            print_main_lr(argv[2]); return 0;
        }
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
                while (line.find('\n') == std::string::npos && line.size() < 1024*1024) {
                    auto size = recv(client, buffer, sizeof buffer, 0);
                    require(size > 0, "Incomplete engine request"); line.append(buffer, size);
                }
                require(line.size() < 1024*1024, "Request too large");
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
