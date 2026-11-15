/* Test-only paced PCM sink: partial writes and a delayed file reopen.
 * Uses ALSA's null device, never the XR18. Captures synthetic samples only. */
#define _GNU_SOURCE
#include <alsa/asoundlib.h>
#include <sndfile.h>
#include <dlfcn.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <unistd.h>
#include <time.h>
#include <errno.h>
#include <stdatomic.h>
static atomic_int opens;
static double last;
static int failed;
static FILE *samples;
static double now(void) {
    struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t);
    return t.tv_sec + t.tv_nsec / 1e9;
}
SNDFILE *sf_open(const char *path, int mode, SF_INFO *info) {
    SNDFILE *(*real_open)(const char*,int,SF_INFO*)=dlsym(RTLD_NEXT,"sf_open");
    if (mode==SFM_READ) {
        int n=atomic_fetch_add(&opens,1)+1;
        FILE *log=fopen(getenv("XR_TEST_OPEN_LOG"),"a");
        fprintf(log,"%d\n",n);fclose(log);
        if(n>=3)usleep(180000);
    }
    return real_open(path,mode,info);
}
snd_pcm_sframes_t snd_pcm_writei(snd_pcm_t *pcm,const void *buffer,snd_pcm_uframes_t count) {
    (void)pcm;
    double t=now();
    if(failed || (last && t-last>.120)){failed=1;return -EPIPE;}
    size_t n=count>137?137:count;
    if(!samples)samples=fopen(getenv("XR_TEST_SAMPLES"),"ab");
    const int32_t *data=buffer;
    for(size_t i=0;i<n;i++)if(data[i*18+16])fwrite(&data[i*18+16],4,1,samples);
    fflush(samples);
    usleep(2800);last=now();return n;
}
