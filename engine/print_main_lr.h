// Included after the engine's PCM, RF64 and bounded-ring helpers.
// Real exports copy USB capture 17/18; no software mix or normalisation is used.
inline void print_main_lr(const fs::path& job_path) {
    std::ifstream input(job_path); json job; input >> job;
    const int rate = job.at("rate");
    require(rate == 44100 || rate == 48000, "Unsupported export sample rate");
    const uint64_t total = job.at("frames"), first = job.at("start_frame"), last = job.at("end_frame");
    require(first < last && last <= total && last-first >= static_cast<uint64_t>(rate/20), "Invalid export section");
    const uint64_t length = last-first, prefix = rate/4, suffix = rate/2;
    const bool simulate = job.value("simulate", false);
    const fs::path output = job.at("output").get<std::string>();
    require(fs::is_directory(output.parent_path()) && !fs::exists(output), "Export output already exists or its folder is absent");
    const auto tracks = job.at("tracks");
    require(tracks.is_array() && !tracks.empty() && tracks.size() <= CHANNELS, "Invalid export tracks");
    std::array<bool,CHANNELS> used{};
    for (const auto& track : tracks) {
        const int channel = track.at("input");
        require(channel >= 1 && channel <= 18 && !used[channel-1], "Invalid export input mapping");
        used[channel-1] = true;
        Sound source(track.at("path").get<std::string>(),SFM_READ);
        require(source.info.channels == 1 && source.info.samplerate == rate &&
                source.info.frames == static_cast<sf_count_t>(total), "Export track format or length changed");
    }
    Pcm playback(job.at("device"),false,rate,simulate), capture(job.at("device"),true,rate,simulate);
    const fs::path temporary = output.string()+".capturing.wav";
    Sound captured(temporary,SFM_WRITE,2,rate);
    auto outbound = std::make_unique<Ring>(), inbound = std::make_unique<Ring>();
    std::atomic<bool> stop{false}, read_done{false}, capture_done{false};
    std::atomic<uint64_t> captured_frames{0};
    std::mutex position_mutex, error_mutex;
    std::string problem;
    const auto fail = [&](const std::string& message) {
        std::lock_guard<std::mutex> guard(error_mutex);
        if (problem.empty()) problem = message;
        stop = true;
    };
    struct Workers {
        std::atomic<bool>& stop; std::atomic<bool>& done;
        std::thread reader, capture, writer;
        void join() {
            stop = true;
            if (reader.joinable()) reader.join();
            if (capture.joinable()) capture.join();
            done = true;
            if (writer.joinable()) writer.join();
        }
        ~Workers() { join(); }
    } workers{stop,capture_done,{},{},{}};
    workers.writer = std::thread([&] {
        try {
            std::array<int32_t,PERIOD*2> stereo{};
            uint64_t written = 0, checkpoint = 0;
            while (!capture_done || inbound->read()) {
                auto block = inbound->read();
                if (!block) { std::this_thread::sleep_for(1ms); continue; }
                for (size_t i=0;i<block->frames;++i) {
                    stereo[2*i] = block->data[i*CHANNELS+16];
                    stereo[2*i+1] = block->data[i*CHANNELS+17];
                }
                require(sf_writef_int(captured.file,stereo.data(),block->frames) == static_cast<sf_count_t>(block->frames), "Main LR export disk write failed");
                written += block->frames; inbound->pop();
                if (written-checkpoint >= static_cast<uint64_t>(rate)) {
                    captured.sync();
                    struct statvfs space{};
                    require(statvfs(output.parent_path().c_str(),&space) == 0, "Export drive disappeared");
                    require(uint64_t(space.f_bavail)*space.f_frsize > job.value("reserve_bytes",uint64_t(0)), "Export drive reached its free-space reserve");
                    checkpoint = written;
                }
            }
        } catch (const std::exception& error) { fail(error.what()); }
    });
    workers.reader = std::thread([&] {
        try {
            std::vector<std::unique_ptr<Sound>> files;
            for (const auto& track : tracks) {
                auto file = std::make_unique<Sound>(track.at("path").get<std::string>(),SFM_READ);
                require(sf_seek(file->file,first,SEEK_SET) == static_cast<sf_count_t>(first), "Export section seek failed");
                files.push_back(std::move(file));
            }
            std::array<int32_t,PERIOD> mono{};
            for (uint64_t position=0; !stop && !exiting && position<prefix+length+suffix;) {
                auto block = outbound->write();
                if (!block) { std::this_thread::sleep_for(1ms); continue; }
                const uint64_t boundary = position<prefix ? prefix : position<prefix+length ? prefix+length : prefix+length+suffix;
                block->frames = std::min<uint64_t>(PERIOD,boundary-position);
                block->position = position; block->data.fill(0);
                if (position>=prefix && position<prefix+length) {
                    for (size_t t=0;t<files.size();++t) {
                        require(sf_readf_int(files[t]->file,mono.data(),block->frames) == static_cast<sf_count_t>(block->frames), "Export source read failed");
                        const int channel = tracks[t].at("input").get<int>()-1;
                        for (size_t i=0;i<block->frames;++i) block->data[i*CHANNELS+channel]=mono[i];
                    }
                }
                position += block->frames; outbound->push();
            }
        } catch (const std::exception& error) { fail(error.what()); }
        read_done = true;
    });
    if (!simulate) workers.capture = std::thread([&] {
        try {
            alsa_ok(snd_pcm_start(capture.handle));
            auto last_audio = std::chrono::steady_clock::now();
            std::array<int32_t,PERIOD*CHANNELS> data{};
            while (!stop && !exiting) {
                long count;
                {
                    std::lock_guard<std::mutex> guard(position_mutex);
                    count = capture.read(data.data());
                    if (count>0) captured_frames += count;
                }
                if (count == -EAGAIN || count == 0) {
                    require(std::chrono::steady_clock::now()-last_audio<2s,"Main LR capture timed out");
                    alsa_ok(snd_pcm_wait(capture.handle,100)); continue;
                }
                require(count != -EPIPE,"Main LR capture overrun: export is incomplete");
                alsa_ok(count); last_audio=std::chrono::steady_clock::now();
                auto block=inbound->write();
                require(block,"Main LR export disk queue full");
                std::copy_n(data.data(),count*CHANNELS,block->data.data());
                block->frames=count; inbound->push();
            }
        } catch (const std::exception& error) { fail(error.what()); }
        capture_done=true;
    });
    auto deadline=std::chrono::steady_clock::now()+5s;
    while (!stop && !exiting && ((outbound->queued()<8 && !read_done) || (!simulate && captured_frames<static_cast<uint64_t>(rate/10)))) {
        require(std::chrono::steady_clock::now()<deadline,"Export audio did not become ready");
        std::this_thread::sleep_for(1ms);
    }
    uint64_t written=0;
    std::vector<int64_t> offsets;
    auto due=std::chrono::steady_clock::now(), progress=due;
    while (!stop && !exiting) {
        auto block=outbound->read();
        if (!block) {
            if (read_done) break;
            std::this_thread::sleep_for(1ms); continue;
        }
        if (simulate) {
            auto target=inbound->write(); require(target,"Simulated capture queue full");
            target->data.fill(0); target->frames=block->frames;
            // An explicitly labelled simulated console return; never used on hardware.
            for (size_t i=0;i<block->frames;++i) {
                target->data[i*CHANNELS+16]=block->data[i*CHANNELS];
                target->data[i*CHANNELS+17]=block->data[i*CHANNELS+1];
            }
            captured_frames+=block->frames; inbound->push();
            due += std::chrono::nanoseconds(block->frames*1000000000ULL/rate);
            std::this_thread::sleep_until(due);
        } else {
            size_t offset=0; auto last_audio=std::chrono::steady_clock::now();
            while (offset<block->frames && !stop && !exiting) {
                const long count=playback.write(block->data.data()+offset*CHANNELS,block->frames-offset);
                if (count == -EAGAIN || count == 0) {
                    require(std::chrono::steady_clock::now()-last_audio<2s,"Export playback timed out");
                    alsa_ok(snd_pcm_wait(playback.handle,100)); continue;
                }
                require(count != -EPIPE,"Export playback underrun: export is incomplete");
                alsa_ok(count); offset+=count; last_audio=std::chrono::steady_clock::now();
            }
        }
        written+=block->frames;
        if (!simulate && snd_pcm_state(playback.handle)==SND_PCM_STATE_RUNNING && offsets.size()<12) {
            std::lock_guard<std::mutex> guard(position_mutex);
            snd_pcm_sframes_t playback_delay=0,capture_delay=0;
            alsa_ok(snd_pcm_delay(playback.handle,&playback_delay));
            alsa_ok(snd_pcm_delay(capture.handle,&capture_delay));
            offsets.push_back(static_cast<int64_t>(captured_frames.load())+capture_delay-
                              (static_cast<int64_t>(written)-playback_delay));
        }
        outbound->pop();
        if (std::chrono::steady_clock::now()-progress>=200ms) {
            const auto done=written>prefix ? std::min(length,written-prefix) : 0;
            std::cout<<json({{"type","progress"},{"frames",done},{"total_frames",length}}).dump()<<'\n'<<std::flush;
            progress=std::chrono::steady_clock::now();
        }
    }
    require(!exiting,"Export cancelled");
    { std::lock_guard<std::mutex> guard(error_mutex); require(problem.empty(),problem); }
    int64_t alignment=0,span=0;
    if (!simulate) {
        require(offsets.size()>=3,"USB stream alignment could not be measured");
        std::sort(offsets.begin(),offsets.end());
        alignment=offsets[offsets.size()/2]; span=offsets.back()-offsets.front();
        require(alignment>=0 && alignment<rate*5 && span<rate/50,"USB stream timing was unstable; export is incomplete");
    }
    const uint64_t crop=static_cast<uint64_t>(alignment)+prefix;
    deadline=std::chrono::steady_clock::now()+2s;
    while (!stop && !exiting && captured_frames<crop+length) {
        require(std::chrono::steady_clock::now()<deadline,"Main LR return ended before the section was captured");
        std::this_thread::sleep_for(5ms);
    }
    workers.join();
    { std::lock_guard<std::mutex> guard(error_mutex); require(problem.empty(),problem); }
    require(!exiting,"Export cancelled");
    captured.sync(); captured.close();
    Sound source(temporary,SFM_READ), result(output,SFM_WRITE,2,rate);
    require(source.info.frames>=static_cast<sf_count_t>(crop+length),"Main LR capture is incomplete");
    require(sf_seek(source.file,crop,SEEK_SET)==static_cast<sf_count_t>(crop),"Main LR capture trim failed");
    std::array<int32_t,PERIOD*2> data{}; double peak=0; uint64_t clipped=0;
    for (uint64_t position=0;position<length;) {
        const auto count=std::min<uint64_t>(PERIOD,length-position);
        require(sf_readf_int(source.file,data.data(),count)==static_cast<sf_count_t>(count),"Main LR capture read failed");
        for (size_t i=0;i<count*2;++i) {
            const double level=std::abs(double(data[i]))/2147483648.;
            peak=std::max(peak,level); if (level>=.99997) ++clipped;
        }
        require(sf_writef_int(result.file,data.data(),count)==static_cast<sf_count_t>(count),"Main LR export finalisation failed");
        position+=count;
    }
    result.sync();result.close();source.close();fs::remove(temporary);
    std::cout<<json({{"type","complete"},{"frames",length},{"sample_rate",rate},{"peak",peak},
        {"clipped_samples",clipped},{"simulated",simulate},{"alignment_frames",alignment},
        {"alignment_span_frames",span}}).dump()<<'\n'<<std::flush;
}
