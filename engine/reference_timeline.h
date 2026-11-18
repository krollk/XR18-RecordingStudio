#pragma once
#include <algorithm>
#include <atomic>
#include <cmath>
#include <cstdint>
#include <vector>
#include <array>

// Immutable audio/anchors, with one command writer and a bounded snapshot on the audio thread.
struct ReferenceTimeline {
    struct Cue { double start,end; std::vector<float> audio; bool fixed=false; };
    struct Settings { double offset=0,scale=1,reference=.65,click=.6,voice=.75; int route=0;
        bool stem_mode=false; std::array<double,5> stems{1,1,1,1,1}; };
    bool stem_sources=false;
    std::atomic<bool> stem_mode{false};
    std::array<std::atomic<double>,5> stems{};
    std::array<double,6> source_gain{1,0,0,0,0,0};
    std::vector<double> beats;
    std::vector<bool> downbeats;
    std::vector<Cue> cues;
    double duration=0;
    double count_in_start=0,count_in_end=0,count_in_interval=1;
    int count_in_beats=4;
    bool isolated_count_in=false, count_in_finished=false;
    std::atomic<unsigned> version{0};
    std::atomic<double> offset{0},scale{1},reference{.65},click{.6},voice{.75};
    std::atomic<int> route{0};
    Settings current;
    double ref_gain=0,click_gain=0,voice_gain=0;
    void publish(const Settings& s) {
        version.fetch_add(1);offset=s.offset;scale=s.scale;reference=s.reference;click=s.click;voice=s.voice;route=s.route;
        stem_mode=s.stem_mode;for(size_t i=0;i<5;++i)stems[i]=s.stems[i];version.fetch_add(1);
    }
    void reset(const Settings& s) {publish(s);current=s;ref_gain=s.reference;click_gain=s.click;voice_gain=s.voice;
        source_gain[0]=s.stem_mode?0:1;for(size_t i=0;i<5;++i)source_gain[i+1]=s.stem_mode?s.stems[i]:0;}
    double mapped(double seconds,const Settings& s) const {return beats.front()+(seconds-beats.front())*s.scale+s.offset;}
    void process(int32_t* data,size_t frames,uint64_t position,int rate,const float* sources=nullptr) {
        const auto before=version.load();
        Settings next{offset.load(),scale.load(),reference.load(),click.load(),voice.load(),route.load()};
        next.stem_mode=stem_mode.load();for(size_t i=0;i<5;++i)next.stems[i]=stems[i].load();
        if(!(before&1)&&before==version.load())current=next;
        const auto s=current;
        const double smooth=1-std::exp(-1./(.005*rate));
        double original=beats.front()+(double(position)/rate-beats.front()-s.offset)/s.scale;
        int bi=int(std::upper_bound(beats.begin(),beats.end(),original)-beats.begin())-1;
        auto cue_time=[&](const Cue& c){return c.fixed?c.start:mapped(c.start,s);};
        int ci=int(std::upper_bound(cues.begin(),cues.end(),double(position)/rate,[&](double t,const Cue& c){return t<cue_time(c);})-cues.begin())-1;
        for(size_t i=0;i<frames;++i) {
            const double seconds=double(position+i)/rate;
            while(bi+1<int(beats.size())&&mapped(beats[bi+1],s)<=seconds)++bi;
            while(ci+1<int(cues.size())&&cue_time(cues[ci+1])<=seconds)++ci;
            ref_gain+=(s.reference-ref_gain)*smooth;click_gain+=(s.click-click_gain)*smooth;voice_gain+=(s.voice-voice_gain)*smooth;
            double pulse=0,speech=0;
            const bool count_in = !count_in_finished && seconds>=count_in_start && seconds<count_in_end;
            const bool lead_in = isolated_count_in && count_in;
            if(count_in) {
                const double tick=(seconds-count_in_start)/count_in_interval;
                const int beat=int(std::floor(tick));
                const double age=(tick-beat)*count_in_interval;
                if(age<.018)pulse=.2*click_gain*std::sin(2*3.141592653589793*(beat%count_in_beats==0?1760:880)*age)*std::exp(-240*age);
            }
            if(!lead_in && bi>=0) {
                const double age=seconds-mapped(beats[bi],s);
                if(age>=0&&age<.018)pulse=.2*click_gain*std::sin(2*3.141592653589793*(downbeats[bi]?1760:880)*age)*std::exp(-240*age);
            }
            if(!lead_in && ci>=0) {
                const auto& cue=cues[ci];
                const double start=cue.fixed?cue.start:mapped(cue.start,s);
                const auto frame=std::llround((seconds-start)*rate);
                if(start>=0&&start+double(cue.audio.size())/rate<=duration&&cue.audio.size()<=size_t(std::max(0.,(cue.end-cue.start)*(cue.fixed?1:s.scale)*rate))&&frame>=0&&size_t(frame)<cue.audio.size())
                    speech=.3*voice_gain*cue.audio[frame];
            }
            double mono=(double(data[i*18+16])+double(data[i*18+17]))/4294967296.;
            if(sources) {
                mono=0;
                for(size_t c=0;c<6;++c) {
                    const double target=c==0?(s.stem_mode?0:1):(s.stem_mode?s.stems[c-1]:0);
                    source_gain[c]+=(target-source_gain[c])*smooth;
                    mono+=(double(sources[i*12+c*2])+sources[i*12+c*2+1])*.5*source_gain[c];
                }
            }
            const double sample=std::clamp((lead_in ? 0. : mono*.5*ref_gain)+pulse+speech,-.99,.99);
            for(size_t c=0;c<18;++c)data[i*18+c]=0;
            if(s.route!=2)data[i*18+16]=int32_t(sample*2147483647.);
            if(s.route!=1)data[i*18+17]=int32_t(sample*2147483647.);
        }
    }
};
