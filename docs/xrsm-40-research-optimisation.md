# Song research and recovery

This describes the XRSM-40 candidate prepared on 26 November 2026. The last recorded Pi installation is the XRSM-80 gap-repair release of 25 November. Its combined build already included the 23 November chart and queue recovery work. The candidate carries that dependency forward.

## From a song request to a playable draft

```mermaid
flowchart TD
    A["Songs request or resume"] --> B{"Usable saved evidence?"}
    B -->|Yes| C["Load matching receipts and measurements"]
    B -->|No| D["Identify song and pin exact recording"]
    C --> E{"Upload with cloud audio disabled?"}
    D --> E
    E -->|Yes| F["Pi-only audio analysis"]
    E -->|No| G["Run outstanding evidence stages"]
    G --> H["Form and independent downbeats"]
    G --> I["Chord intervals and tonal estimates"]
    G --> J["Lyric text and sung occurrences"]
    H --> K["Reconcile on the recording clock"]
    I --> K
    J --> K
    F --> K
    K --> L{"Enough evidence to place cues?"}
    L -->|Yes| M["Place cues and validate playback"]
    L -->|Partial| N["Retain seconds, gaps and open checks"]
    M --> O["Save draft and evidence report"]
    N --> O
```

| Stage | Service or component | Decision and fallback |
| --- | --- | --- |
| Identity and discovery | Studio, OpenAI Responses web search, reference downloader or local upload | A supplied reference is pinned by SHA-256 and decoded duration. A conflicting title or artist yields a provisional draft for the selected audio. When a pinned recording exists, source search can fail without discarding it. An upload with cloud audio disabled follows the Pi-only branch. |
| Form and meter | Replicate All-In-One structure analyzer and Beat This | Compare downbeats and counts. Preserve an independent grid when section names or counts cannot be defended. Complete 4/4 manual counts can map that grid after a fingerprint, duration, count and boundary check. A mismatch leaves the map pending. |
| Harmony | Replicate CNN-LSTM chord detector, Pi spectral worker, OpenAI Code Interpreter fallback, published chart search | Keep audio intervals in seconds before musical coordinates exist. The spectral worker compares short-time Fourier and constant-Q measurements. Report an estimated key only when both methods support it. Keep sourced and acoustic labels available for review. Chart provenance and measured coverage remain visible. |
| Vocals | Sourced lyric text, ElevenLabs Cue alignment, Scribe transcription and targeted OpenAI Whisper excerpts | Preserve order and repeated text. A repaired repeat needs a unique matching onset in a fully covered bracket between two accepted lines. An onset repair leaves the ending unknown. Up to three filtered excerpts can examine unresolved phrases. |
| Placement and grading | Studio Python workers, browser reference player, advisory evidence review | Project measured seconds onto the same piecewise beat clock used by the player. Within a bar without labelled beats, interpolate between the retained boundaries. Older songs without a valid new grid use their original section clock. Report readiness for playback, musical concerns and independent verification separately. |

## Errors and retries

The full research attempt has a 15-minute job budget. Within it, hosted structure and chord predictions allow up to 180 seconds, Beat This up to 150 seconds and the transcript up to 120 seconds. Prediction deadlines include provider queue time. Each stage reserves time to save progress. A short remaining window leaves the stage resumable. At the transport level, Replicate reads can retry transient connection failures and HTTP 408, 429, 500, 502, 503 or 504 up to three total attempts within a 20-second retry window. Prediction creation uses one POST per recorded attempt.

```mermaid
flowchart TD
    A["Look up request and recording fingerprints"] --> B{"Existing receipt?"}
    B -->|Succeeded| C["Validate and reuse stored output"]
    B -->|Pending with ID| D["Poll the original prediction"]
    B -->|Submission uncertain| E["Record uncertainty and block duplicate"]
    B -->|None| F["Submit and persist receipt"]
    F --> D
    D --> G{"Terminal outcome?"}
    G -->|Success| C
    G -->|Confirmed failure| H{"Eligible cause, time and retry left?"}
    H -->|Yes| I["Submit one recorded retry"]
    I --> D
    H -->|No| J["Use fallback or retain partial evidence"]
    G -->|Still pending| K["Retain ID for resume"]
```

The retry rules cover pre-start queue expiry, a qualifying terminal abort under an older shorter deadline, and a queue-heavy abort where at least 75% of the original allowance was spent waiting and at least 95% had elapsed. The structure detector can retry a confirmed transient model-weight download timeout. A new retry needs at least 45 seconds. Recording, model and request identity limit reuse. Completed cloud-chroma v3 receipts can supply chord intervals across the v4 upgrade, while an unresolved v3 submission blocks another paid container. Stage receipts keep queue time, execution time, total elapsed time and available provider failure detail. Missing provider timestamps stay missing.

## Priorities and acceptance evidence

| Priority | Change | Acceptance evidence or remaining measurement |
| --- | --- | --- |
| P1 | Compare public and dedicated detector execution | Receipt comparator rejects mismatched recordings, versions, configurations and reused prediction IDs. Terminal failures remain in the denominator. Actual matched runs on a preloaded deployment are outstanding. |
| P1 | Recover a usable independent bar grid | Tests cover a consistent manual map, a wrong recording hash, conflicting geometry and alternate detected grids. Timeline audition on the Pi is outstanding. |
| P1 | Estimate the key from the recording | Two acoustic profiles must agree with correlation of at least 0.65 and a lead of at least 0.06 over the next candidate. Tests cover agreement, conflict, weak separation and inadequate tonal information. The model covers major and minor; modal repertoire can remain unresolved. |
| P1 | Repair disputed lyric occurrences | Bounded, vocal-frequency filtered excerpts and accepted context can resolve a repeated line. Tests cover an isolated occurrence, incomplete coverage and multiple plausible occurrences. Independent vocal timestamp labels for the band recordings are outstanding. |
| P2 | Benchmark chord accuracy separately from coverage | An offline GuitarSet adapter pairs microphone recordings with their performance annotations. A fixture exercises ZIP reading, decoding, production DSP and scoring. The external corpus run is outstanding. |
| P2 | Expose queue, execution and failure details | Receipt tests exercise successful, aborted and incomplete provider telemetry and retention across resume. |
| P2 | Distinguish playback readiness and musical confidence | A playable draft with disputed bar evidence reports validated playback and open musical review. Advisory model agreement cannot itself mark independent verification complete. |
| P2 | Follow tempo changes in the reference player | Backend and frontend tests cover nonuniform measured beats, downbeat-only bars, section transitions and the legacy clock. |

## Reproduce the measurements

- Run `python -m scripts.compare_detector_runs public.json dedicated.json` on two JSON arrays. Each entry contains an `audio_sha256` and a terminal provider response in `receipt`. Use a distinct provider prediction ID for every attempt, the same audio, pinned model version, model options and deadline policy. Record cold and warm trials separately. Compare successes over all attempts and the observation counts beside medians.
- Run `python -m scripts.benchmark_guitarset audio_mono-mic.zip annotation.zip` with local GuitarSet 1.1.0 archives and FFmpeg. Select a specific comping track with `--track`. The output includes reference and annotation hashes and total annotated, covered and exact-label seconds. Divide each numerator by annotated time. A supported root/fifth is partial harmonic evidence and may fail an exact published label. [GuitarSet release](https://zenodo.org/records/3371780)
- The synthesized 16-second C/F/G progression scored 16.0 exact chord seconds. Both key candidates were C major, with one below the acceptance threshold. The retained *Love Spreads* recording matched its historical SHA-256. It took 12.0 seconds on the Windows host to analyse the 347.09-second conversion and produce 56 chord intervals. The short-time Fourier method selected A minor and the constant-Q method selected D major, so the report left the key unresolved. That replay has no independent gold chord or key labels.
- On 2,000 aligned chord intervals per detector, the median of three desktop runs of the overlap reconciliation fell from 356.4 ms to 1.38 ms. This measures one reconciliation function. It excludes downloads, detector inference and playback.

The chord scorer recognises enharmonic root spellings and conventional major-triad shorthand. It preserves quality, extensions and explicit bass distinctions. Unlabelled reference time is excluded. An abstention during annotated time lowers coverage.

## Release and rollback

For a Windows operator with the OpenSSH alias `xr18`, put `deploy/install_xrsm40.py` beside the issued `xrsm40-research-optimisation.pyz` and run `python install_xrsm40.py`. The launcher checks the issued digest at both ends, stages through the administrator's SSH session, submits one guarded update through Studio and waits for the engine, current release and rollback target. An interrupted acknowledgement triggers status polling. A successful run prints `Verified active release` or `Already active and healthy`.

The final targeted Windows run passed 122 Python tests. One test requires the Linux native engine and was skipped. All 87 JavaScript tests passed, TypeScript type-checking passed and Vite produced the release UI. Packaging verified every payload digest, and the regression suite rejected a deliberately corrupted worker. Extracted from the final release, the worker reproduced every interval and the tonal decision on the retained Love Spreads recording in 14.6 seconds on the build host.

| Full Windows appliance suite | Passed | Skipped | Failed | Errors |
| --- | ---: | ---: | ---: | ---: |
| XRSM-80 baseline `ab92686` | 706 | 82 | 144 | 30 |
| XRSM-40 implementation `5518b67` | 726 | 82 | 144 | 30 |

All 174 failing or errored test identifiers matched between the final and baseline runs. Unix socket support and the Linux account module are among the missing dependencies. One earlier candidate run also failed a click-return timing assertion. That case passed in isolation on both revisions and in both final full-suite runs.

Build with `python deploy/research_optimisation_release.py artifacts/xrsm40-research-optimisation.pyz`. The package verifies 21 payload files, checks that the installed baseline matches the known combined UI, and retains the installed native engine. The approved baseline is `studio-20261125-xrsm-80-gap-repair`. The candidate is `studio-20261126-xrsm-40-research-optimisation`.

The prepared package SHA-256 is `60b49efece9ca000016461d7d0334c28379d13ef59b4ce89bcfab43ba2e4d2ac`. On the LAN, check this digest before staging with `sudo python3 xrsm40-research-optimisation.pyz`. Use Setup's guarded update while the recorder is idle. Verify the active release, research readiness and a retained recording's research and playback reports. The previous release is the rollback target through Setup. Remote staging, activation and rollback remain unverified for this candidate because this session's SSH connection to port 22 was denied before authentication.
