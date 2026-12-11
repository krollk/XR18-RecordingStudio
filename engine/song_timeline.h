#pragma once
#include <nlohmann/json.hpp>
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <deque>
#include <stdexcept>
#include <string>
#include <vector>

// This clock is advanced only by audio frames. History lets the display/capture
// follow the audible frame (submitted frames minus ALSA's output delay).
class SongTimeline {
public:
    using J = nlohmann::json;
    struct Section { std::string id, name, label, meter; int bars, pulses; double bpm; };
    struct Beat {
        uint64_t frame = 0, bar_frame = 0;
        double beat_frames = 0;
        int bar = 0, beat = 1, pulses = 4, section = -1, section_bar = 0, count_bar = 0, count_bars = 0, offset = 0;
        double bpm = 120;
        std::string phase, meter, phrase;
    };
    std::vector<Section> sections;
    J cues;
    Beat current;
    int total = 0, count = 0, rate, offset = 0;
    bool capture, preview;
private:
    double exact_frame = 0, base_bpm;
    std::string base_meter, pulse;
    int absolute_bar = 0, destination_bar = 1, last_bar = 0;
    std::deque<Beat> history;
    static void check(bool good, const char* why) { if (!good) throw std::runtime_error(why); }
    static bool valid_tempo(double value) { return std::isfinite(value) && value >= 30 && value <= 300; }
    int pulses(const std::string& meter) const {
        const std::vector<std::string> valid = {"2/4","3/4","4/4","5/4","7/4","6/8","7/8","9/8","12/8"};
        check(std::find(valid.begin(), valid.end(), meter) != valid.end(), "Unsupported song meter");
        int n = std::stoi(meter);
        return pulse == "dotted" && (meter == "6/8" || meter == "9/8" || meter == "12/8") ? n/3 : n;
    }
    void enter_bar(int delta) {
        current.bar = destination_bar+std::max(0, absolute_bar-count);
        current.count_bar = absolute_bar+1;
        current.count_bars = count;
        current.phase = absolute_bar < count ? "count-in" : (!capture && last_bar && current.bar > last_bar ? "completed" : "song");
        int target = std::max(1, current.bar), first = 1;
        current.section = sections.empty() ? -1 : int(sections.size())-1;
        for (size_t i=0; i<sections.size(); ++i) {
            if (target < first+sections[i].bars) { current.section = int(i); break; }
            first += sections[i].bars;
        }
        first = 1;
        for (int i=0; i<current.section; ++i) first += sections[i].bars;
        current.section_bar = sections.empty() ? target : target-first+1;
        double minimum = base_bpm, maximum = base_bpm;
        if (!sections.empty()) {
            minimum = maximum = sections[std::max(0,current.section)].bpm;
            for (size_t i=std::max(0,current.section); i<sections.size(); ++i) {
                minimum = std::min(minimum, sections[i].bpm); maximum = std::max(maximum, sections[i].bpm);
            }
        }
        offset = std::clamp(offset+delta, int(std::ceil(30-minimum)), int(std::floor(300-maximum)));
        current.offset = offset;
        const Section* section = current.section < 0 ? nullptr : &sections[current.section];
        current.bpm = (section ? section->bpm : base_bpm)+offset;
        current.meter = section ? section->meter : base_meter;
        current.pulses = section ? section->pulses : pulses(base_meter);
        current.beat_frames = double(rate)*60/current.bpm;
        current.bar_frame = current.frame;
        current.phrase.clear();
        if (current.phase == "count-in" && absolute_bar == count-1 && !sections.empty()) {
            current.phrase = section->label;
        } else if (current.phase == "song" && section) {
            if (current.section_bar == section->bars && current.section+1 < int(sections.size())) {
                current.phrase = sections[current.section+1].label;
            }
        }
        if (current.phase == "song" && section) {
            for (const auto& cue : cues) {
                if (cue.at("section_id") == section->id && cue.at("bar") == current.section_bar) {
                    current.phrase = cue.at("text").get<std::string>();
                }
            }
        }
    }
public:
    SongTimeline(const J& plan, int sample_rate) : cues(plan.at("cues")), rate(sample_rate),
        capture(plan.value("capture",false)), preview(plan.value("preview",false)), base_bpm(plan.at("bpm")), base_meter(plan.at("meter")), pulse(plan.value("pulse","dotted")) {
        check(valid_tempo(base_bpm), "Invalid base song tempo"); pulses(base_meter);
        check(pulse=="dotted" || pulse=="written", "Invalid song pulse");
        count = plan.at("count_in"); check(count==0 || count==1 || count==2 || count==4, "Invalid song count-in");
        check(plan.at("sections").is_array() && plan.at("sections").size()<=128, "Invalid song sections");
        for (const auto& s : plan.at("sections")) {
            check(s.at("bars").is_number_integer(), "Song lengths must be whole bars");
            Section next{s.at("id"), s.at("name"), s.at("label"), s.at("meter"), s.at("bars"), 0, s.at("bpm")};
            check(next.bars>0 && next.bars<=10000 && valid_tempo(next.bpm), "Invalid song section");
            check(!next.id.empty() && !next.name.empty() && next.label.size()<=480, "Invalid song label");
            for (auto& previous : sections) check(previous.id != next.id, "Duplicate section ID");
            next.pulses = pulses(next.meter); total += next.bars; sections.push_back(next);
        }
        check(total<=100000, "Song is too long");
        check(cues.is_array() && cues.size()<=256, "Invalid song cues");
        std::vector<std::pair<std::string,int>> occupied;
        for (const auto& cue : cues) {
            std::string id = cue.at("section_id");
            check(cue.at("bar").is_number_integer(), "Invalid cue bar");
            int bar = cue.at("bar");
            auto section = std::find_if(sections.begin(),sections.end(),[&](const auto& s){return s.id==id;});
            check(section!=sections.end() && bar>0 && bar<=section->bars, "Cue lies outside its section");
            check(cue.at("text").is_string() && cue.at("text").get<std::string>().size()<=480, "Invalid cue text");
            auto key=std::make_pair(id,bar);
            check(std::find(occupied.begin(),occupied.end(),key)==occupied.end(), "Duplicate cue bar"); occupied.push_back(key);
        }
        check(!capture || sections.empty(), "Capture must use a steady base click");
        last_bar = total;
        if (plan.contains("audition_range")) {
            const auto& range = plan.at("audition_range");
            check(!capture && !preview && !count && range.is_array() && range.size()==2 &&
                  range[0].is_number_integer() && range[1].is_number_integer(), "Invalid audition range");
            destination_bar = range[0]; last_bar = range[1];
            check(destination_bar >= 1 && destination_bar <= last_bar && last_bar <= total, "Audition outside song");
        }
        enter_bar(0); history.push_back(current);
    }
    void jump(int section, uint64_t frame, int delta) {
        destination_bar = 1;
        for (int i=0; i<section; ++i) destination_bar += sections[i].bars;
        count = 2;
        absolute_bar = 0;
        exact_frame = double(frame);
        current.frame = frame;
        current.beat = 1;
        enter_bar(delta);
        history.push_back(current);
    }
    uint64_t next_frame() const { return uint64_t(std::llround(exact_frame+current.beat_frames)); }
    bool next_is_bar() const { return current.beat==current.pulses; }
    void advance(int delta=0) {
        exact_frame += current.beat_frames;
        current.frame = uint64_t(std::llround(exact_frame));
        if (++current.beat>current.pulses) { current.beat=1; ++absolute_bar; enter_bar(delta); }
        history.push_back(current);
        while (history.size()>128) history.pop_front();
    }
    J position(uint64_t audible) const {
        auto at = history.begin();
        for (auto it=history.begin(); it!=history.end() && it->frame<=audible; ++it) at=it;
        const auto& b=*at;
        const Section* s = b.section<0 ? nullptr : &sections[b.section];
        const auto next = s && b.section+1<int(sections.size()) ? sections[b.section+1].name : "";
        const int nearest = b.phase=="count-in" ? b.bar :
            b.bar + (double(audible-b.bar_frame)*2 >= b.beat_frames*b.pulses ? 1 : 0);
        return {{"phase",b.phase},{"song_bar",b.phase=="count-in" ? 0 : b.bar},{"section_bar",b.phase=="count-in" ? 0 : b.section_bar},
                {"beat",b.beat},{"beats",b.pulses},{"bpm",b.bpm},{"meter",b.meter},{"offset",b.offset},
                {"section_id",s ? s->id : ""},{"section_name",s ? s->name : (capture ? "Rehearsal capture" : "Metronome")},
                {"section_bars",s ? s->bars : 0},{"upcoming",next},{"total_bars",total},
                {"count_in_bar",b.phase=="count-in" ? b.count_bar : 0},{"count_in_bars",b.count_bars},
                {"nearest_bar",nearest},{"audible_frame",audible},{"cue",b.phrase},
                {"beat_frame",b.frame},{"bar_frame",b.bar_frame},{"beat_frames",b.beat_frames}};
    }
    J next_beats(uint64_t audible, int pending_delta, size_t limit) const {
        J result = J::array();
        for (const auto& event : history) {
            if (event.frame > audible && result.size() < limit) result.push_back(position(event.frame));
        }
        auto future = *this;
        while (result.size() < limit) {
            const bool next_bar = future.next_is_bar();
            future.advance(next_bar ? pending_delta : 0);
            if (next_bar) pending_delta = 0;
            result.push_back(future.position(future.current.frame));
        }
        return result;
    }
};
