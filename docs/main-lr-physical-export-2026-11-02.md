# Real Main LR export — 2 November 2026

At the user's request, ran one audible real export of **The hub / take-0001 → Song start**, from 39.50502083333333 to 230.77 seconds, through the installed application's normal export API. No processing or level-control test writes were made. Export ID: `f259739963554e51b984075788746e34`; source generation: `gen-84b310c7c4614907808a7a8807fd350c`.

## Result

The real XR18/Pi capture completed successfully and published WAV and MP3. Hardware metadata identifies `XR18-32-9B-0F`, `simulated: false`, and source `Main LR post-fader`. Both files were downloaded from the application's normal download links and fully decoded with FFmpeg's error-failing mode, with no decode errors. Each decoded to **9,180,719 stereo frames at 48 kHz**, or **191.264979 seconds** (3:11.265 displayed).

- WAV: 24-bit PCM in RF64/WAV; 55,084,418 bytes. Left/right peaks were approximately −3.122/−3.190 dBFS; RMS approximately −23.325/−23.892 dBFS. No full-scale clipped samples were detected.
- MP3: stereo, 48 kHz, encoded at 192 kbit/s; 4,591,916 bytes. Both decoded channels had non-silent, finite audio and no full-scale clipped samples.
- Full-resolution decoded MP3/WAV correlation was approximately **0.999847 left / 0.999825 right**, with no decoder alignment offset detected. This confirms matching content with the expected lossy-encoding differences; it is not a bit-identical claim.
- Native USB alignment measurement reported 4,945 frames and a one-frame span between timing samples. This is a stable driver timing measurement, not an independent calibration of console DSP latency or an analogue-output null test.

SHA-256:

```text
WAV d7e3d9260b810075191531c6c4a4c56ded2c150be4399228d158115e00055064
MP3 a57f4a982e5188bba6f5c28d80cd5b4156ecbaa4877ac071e30125632a752f64
```

## Main LR and processing

Independent read-only OSC queries during capture confirmed:

```text
physical Main source       LR (0)
USB send 17 source          Main L (36)
USB send 18 source          Main R (37)
both USB send taps          POST / post-fader (10)
```

Behringer's X AIR manual, page 43, places the Main stereo post-fader output after its dynamics, insert, EQ, mute, balance and fader. Channels and stereo FX returns feed this Main bus. The source/tap enum values were checked against the X AIR protocol implementation used by the project. This verifies that the exported digital signal follows the console processing path rather than the retired software mix.

The live Main LR EQ was enabled in PEQ mode, with all six band gains at 0 dB (low/high shelves and four parametric bands). Its compressor and insert were off. All 16 mic-channel EQ switches were on; nine had nonzero band gains. Input compressors were enabled on channels 1 and 16. All four FX returns were enabled, assigned to Main LR and had nonzero fader levels. Thus channel EQ and enabled channel dynamics are included; routed FX returns and configured Main processing are included by the same signal path. A bypassed processor contributes no processing. No EQ/dynamics bypass A/B or subjective listening comparison was performed.

Manufacturer manual: [X AIR User Manual](https://cdn-media.empowertribe.com/ffe0de45e14541f797928d639a8933b2/M_BE_0605-AAA_X-AIR_EN.pdf#page=43). Protocol reference: [X AIR source and tap enums](https://github.com/pmaillot/X32-Behringer/blob/master/XAirSetScene.h).

## Restoration and observed changes

The original USB sends were restored exactly. Full source routing and speaker routing matched the pre-export snapshot. Main EQ, dynamics, insert, FX return controls and all other captured processing switches remained unchanged. The recorder finished idle, with the take loaded and the pre-existing Soundcheck source-routing state retained.

Of the 158 captured level/preamp parameters, **154 matched**. Four input faders changed between the before/after snapshots: channels **1, 4, 5 and 6**. Their source and exact timing were not established. They were left in place; no automatic level restoration was performed. Any adjustments made while capture was running are included in the export.

Evidence is in ignored `artifacts/main-lr-physical-20261102/`: before/during/after OSC snapshots, actual export metadata, full decode probes, numerical analysis, downloaded audio files, read-only audit/analysis scripts and a rendered copy of the manufacturer's signal-flow diagram. The completed export panel and compact analysis are retained under `docs/assets/main-lr-physical-2026-11-02/`. The actual sound from the PA/speakers was not independently recorded or heard by the agent; this was a digital-return, routing and file-content verification.
