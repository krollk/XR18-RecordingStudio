// Isolated deterministic transport harness. No installed engine changes.
// Output 17: reference (or synthetic reference pulses); 18: mapped click.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <fstream>
#include <iostream>
#include <vector>
#include <sys/mman.h>
#include <sys/stat.h>
#include <fcntl.h>
#include <unistd.h>
int main(int argc,char**argv){
 if(argc!=5)return 2;
 int fd=open(argv[1],O_RDONLY);struct stat st{};
 if(fd<0||fstat(fd,&st)||st.st_size<4)return 3;
 auto*audio=(float*)mmap(nullptr,st.st_size,PROT_READ,MAP_PRIVATE,fd,0);
 if(audio==MAP_FAILED)return 4;
 int64_t length=st.st_size/4, source=0, out=0;
 std::vector<int64_t> beats;std::ifstream map(argv[2]);int64_t b;
 while(map>>b)beats.push_back(b);
 if(beats.empty()||!std::is_sorted(beats.begin(),beats.end()))return 5;
 const bool synthetic=std::string(argv[3])=="synthetic";
 const bool navigate=std::string(argv[4])=="navigate";
 const int64_t total=navigate?48LL*48000:length;
 std::ofstream events("events.jsonl");
 std::vector<unsigned char> block(512*18*3);
 bool paused=false;int epoch=0;
 for(;out<total;){
  int n=std::min<int64_t>(512,total-out);std::fill(block.begin(),block.end(),0);
  for(int i=0;i<n;++i,++out){
   if(navigate && out%48000==0){
    int t=out/48000;bool changed=true;
    if(t==8||t==22||t==36)paused=true;
    else if(t==10||t==24||t==38)paused=false;
    else if(t==14)source=beats.at(std::min<size_t>(20,beats.size()-1));
    else if(t==28)source=beats.at(std::min<size_t>(4,beats.size()-1));
    else if(t==40)source=beats.at(std::min<size_t>(50,beats.size()-1));
    else changed=false;
    if(changed)events<<"{\"output_frame\":"<<out<<",\"source_frame\":"<<source<<",\"paused\":"<<(paused?"true":"false")<<",\"epoch\":"<<++epoch<<"}\n";
   }
   double ref=0,click=0;
   if(!paused && source<length){
    auto it=std::upper_bound(beats.begin(),beats.end(),source);
    int64_t distance=it==beats.begin()?48000:source-*std::prev(it);
    if(distance<240)click=.15*std::sin(2*3.141592653589793*2000*distance/48000)*std::exp(-distance/70.);
    ref=synthetic?click:audio[source]*.20;
    ++source;
   }
   for(int ch=16;ch<18;++ch){
    int32_t v=std::llround(std::clamp(ch==16?ref:click,-.95,.95)*8388607);
    size_t p=(i*18+ch)*3;block[p]=v&255;block[p+1]=(v>>8)&255;block[p+2]=(v>>16)&255;
   }
  }
  std::cout.write((char*)block.data(),n*18*3);if(!std::cout)return 6;
 }
 munmap(audio,st.st_size);close(fd);
}
