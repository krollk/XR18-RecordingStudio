# Native cloud song research

Current route: one Research song job, with title, artist and optional version. Original album recording is the default. The Pi retrieves public official audio, invokes native OpenAI services, and validates a reviewable draft. No local neural models, model-weight uploads or custom cloud containers are part of the active route.

The screen is gated by credential unlock and fresh agent/model reachability. Research continues when its dialog closes. Existing songs and recordings are preserved. The current Sympathy pilot reuses its existing $5 budget and previously sourced baseline.

The live native-cloud short test completed on 12 November 2026 and FAILED the timing checks. Two overlapping GPT-Audio-1.5 observations produced zero passing lyric cues out of eight checked at a 0.35-second tolerance; seven matched cues disagreed by 0.5–3.5 seconds and one was missing. Neither observation returned chord timings. An independent Whisper timestamp comparison also failed. These are consistency checks, not calibrated accuracy measurements. The full song was not run and the song library was not modified.

Recorded API usage for this test, including the initial interrupted request, prices to $0.075309. The project dashboard moved from $3.66 to $3.73 (rounded totals), with all five new Responses/Chat requests reflected in the request and token counts. Exact billed cost cannot be recovered from those rounded totals; earlier setup costs are excluded from the usage figure. Both Sol and Astra rejected proceeding, with Sol's evidence review costing $0.003174 versus Astra's $0.01632. They reviewed the same evidence, not the audio itself.

The saved agent instructions were updated and checked. The controller uses Responses/native Audio/Chat APIs, not the failing hosted Agents run transport. Active release: studio-20261112-native-song-research-r3; installation preservation checks passed, seven native backend tests passed, and the frontend build passed. Full chord verification is NOT complete. The timestamp compatibility model whisper-1 has a documented shutdown date of 26 February 2027. See the [test report](../../artifacts/pi-audio-fallback-20261112/native-short-report.md).

See scripts/song_native_research.py, scripts/song_native_audio.py, and the latest artifact WORKING-NOTES.md for exact status.

--- Historical implementation notes (superseded) ---

# Hosted song analysis called from the Pi

## Current cloud test — 2026-11-12

The installed `studio-20261112-cloud-timing` release uses background Responses
with hosted shell as a workaround for the Agents session startup error. Both
requested models have executed a real audio decoding probe successfully. The Pi
has uploaded the official album reference to the new cloud workspace. Package
imports succeeded, but setup failed because model downloads returned proxy errors
and the virtual environment exceeded the container file limit. Full lyric and
chord timing verification is still pending. The saved agent instructions were
updated and checked through the API.
The workaround uses those instructions and tools; it does not execute the saved
agent ID. See [the comparison record](cloud-benchmark.md).

The cloud plan runs a short acoustic gate, full numerical analysis, then Sol and
Astra reviews of the same artifacts. It records each stage's tokens separately.
The Pi independently validates the results and saves a separate song only after
the gates pass. This compares model reviews of shared measurements, not two
independent end-to-end audio pipelines. The PC is not a runtime dependency.

The following sections describe the earlier Agents API implementation and its
diagnostic history.

The saved agent is **XR18 Album Research and Timing QC** in **XR-RecordingStudio**.
IDs are recorded in `deployment.json`. The Pi orchestrates network requests and
validates results; the OpenAI-hosted environment runs the audio models. No PC or
manually uploaded MP3 is required by the design. Hosted jobs use the project's
API billing and any credits available to it. The API-startup error remains
unresolved; the [Pi CPU fallback](../../docs/pi-audio-verification.md) avoids that
API and uses no API credit.

## Flow

1. In Songs, open Research a recording, check title/artist and optional version,
   then select **Analyse album audio**. An existing source map is supplied when
   available. The default is the original album performance; disclose the actual
   digital mastering used for the reference.
2. The Pi creates a hosted session without a model turn, saves its ID, waits for
   the environment to become ready, then sends the request using an idempotency
   key. One unfinished job is permitted at a time.
3. The hosted agent resolves the recording, researches sources and analyses actual
   audio. If its network cannot retrieve the official reference, it exports
   `reference-request.json`. The Pi validates the exact title, artist, album and
   channel against provider metadata, retrieves a bounded public WebM audio file,
   checks duration, fingerprints it, uploads it, and resumes the same session.
4. The agent exports `song-map.json`, `quality-report.json`,
   `source-manifest.json` and `report.md`. The Pi accepts artifacts only from the
   completed turn. It checks source identity, audio hash, decoded duration,
   chronological bounds, lyric preservation, chord coverage, per-item evidence
   and playback coordinates. Mechanical failures get up to two corrective turns.
5. A passing result becomes a reviewable draft. Saving it remains the app's normal
   library action. The caller cannot change the mixer or recorder.

The UI can close while a job runs. Its random job ID permits reading that job's
progress after the credential cookie expires; it grants no new paid API actions.
Starting, resuming and cancelling require an unlocked song-lookup session.
Credentials are held in memory for the authorized job and never written into job
files or sent into the analysis sandbox. After a Pi restart, unlock and resume the
same hosted session. Uncertain session creation is not automatically retried.

## Limits and honest uncertainty

- The caller stops monitoring and sends cancellation at six hours while running.
  If the Pi is off, its local timer cannot cancel cloud work; inspect the hosted
  run in OpenAI Platform when necessary.
- Public reference retrieval currently supports official YouTube album tracks
  with matching provider metadata, up to 30 MiB and 30 minutes. No browser cookies,
  authentication, CAPTCHA or DRM bypass is used. Source availability can change.
- One automatic reference upload is allowed per job. Files API uploads expire
  after 24 hours; completed artifacts and local reports are retained.
- Alignment agreement is a heuristic, not calibrated confidence. Every lyric and
  chord item must include evidence and uncertainty. Chord-root evidence alone
  does not prove full voicing. The app does not treat an agent's blanket
  `all_timings_verified` assertion as a playback guarantee.
- Missing or invalid results remain incomplete and do not replace a saved song.
  Existing source text must survive in order. A genuine lyric-text correction or
  removal of score events currently needs review because the importer rejects
  those changes rather than silently losing material.
- No cross-session audio-feature cache is implemented yet. The agent can reuse
  its workspace within the same job; resuming does not create another session.

## Verification so far

The saved hosted environment provisioned and imported its checked audio packages.
A live diagnostic showed YouTube blocked by the hosted network proxy. The exact
Pi fallback retrieved the official Sympathy for the Devil digital album audio,
validated metadata and measured 378.161 seconds for the downloaded stream. This
does **not** establish lyric or chord timing accuracy.

The corrected Pi release `studio-20261111-hosted-song-agent-r2` is installed.
Two API-created GPT-6 Astra turns failed before tool execution. The second failed
with a connected environment, so waiting for readiness did not resolve it. Its
downloaded trace reports only a generic internal error; the cause is unresolved.
The saved agent now uses GPT-6.1 Sol with the same instructions and medium effort.
That controlled comparison also failed before tools, with a connected environment.
A subsequent dashboard session without a sandbox completed a minimal response.
The project key shows full permissions and the account has available credit.
The Pi's saved diagnostic also failed with `internal_error` for a minimal initial
message and no sandbox. Later diagnostic cases were skipped. A replacement API
key passed model access and created a hosted session, but its first turn failed
before tools as well. The exact cause remains unknown. A separate normal song
lookup through the Responses API timed out at its 180-second limit.

A reproduction report and safe request IDs are saved in
`artifacts/hosted-song-agent-20261111/r2/api-failure-report.md`; they have not been
sent to support. Further identical full-song retries are stopped pending useful
diagnostic evidence or a change in the underlying API behavior.
No corrected song has been imported. Hosted alignment and the automatic
Pi-to-Files-API audio upload remain unproven end to end.

The downloader is the official platform-independent yt-dlp release 2026.10.26;
its SHA-256 matched the publisher's release checksum. The release installer pins
the live backend and preserves the existing native engine, library and mixer
state. The new worker uses the app's existing aiohttp runtime, a pinned standalone
downloader and ffprobe on the Pi. Heavy audio-model packages are hosted.

API references checked during implementation:
- https://developers.openai.com/api/docs/guides/agents-api/sessions
- https://developers.openai.com/api/docs/guides/agents-api/environments/files
- https://developers.openai.com/api/reference/resources/beta/subresources/agents/subresources/sessions/subresources/turns/methods/list
- https://developers.openai.com/api/reference/resources/files/methods/create
