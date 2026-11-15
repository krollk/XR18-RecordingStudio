# Native cloud timing result — 12 November 2026

The short Sympathy for the Devil test completed and failed. Two overlapping GPT-Audio-1.5 observations disagreed by 0.5–3.5 seconds on seven matched lyric cues, omitted another cue, and returned no chords. No cue passed the 0.35-second overlap check. The independent Whisper first-word check also failed. Full-song analysis was therefore not run. These are consistency checks, not calibrated accuracy measurements.

Both Responses evidence reviews rejected proceeding: Sol used1,187 input/80 output tokens ($0.003174); Astra used1,187 input/89 output ($0.01632). Neither review model heard the audio. Sol was approximately five times cheaper for the same rejection decision. This cannot establish comparative musical accuracy.

All six paid requests in this test, including the initially interrupted audio request, total $0.075309 at published rates. Dashboard rounded project totals increased from $3.66 to $3.73; all five Responses/Chat requests are reflected in its counts. Earlier setup costs are separate; exact per-test billed cost cannot be inferred from rounded totals. No new containers or model weights were used. [Detailed report](../../artifacts/pi-audio-fallback-20261112/native-short-report.md).

--- Earlier cloud-container comparison below is historical; that route is retired. ---

# Cloud comparison protocol

Status: both models passed real Responses inference and hosted audio decoding
on 2026-11-12. No cloud lyric/chord timing benchmark has completed yet.

The first run used26 tokens per model for inference and1,413 per model for the
audio-tool probe (1,145 input,268 output;98 reasoning tokens included in output).
The measured cloud audio phase took12.31 seconds for Sol and35.35 for Astra.
Both produced the expected clip hash,640,000 frames at16kHz,mono, and identical
RMS measurements. This small probe is insufficient to compare musical accuracy
or establish a general speed advantage.

The first timing environment request failed with HTTP 400 because the organisation
disabled container network access. The user approved a restricted nine-domain
allowlist, which is now saved. Resuming the same job created a 16 GB workspace,
uploaded the reference and toolkit, and updated the saved agent instructions.
Cloud setup then failed: the generated virtual environment exceeded the API's
1,000-file limit (5,767 files reported), and all three pinned model downloads
returned proxy errors. Packages imported successfully, but no source separation
or acoustic timing measurement ran. Failed setup usage was null, so its charge
cannot be inferred as zero. Musical analysis and import are not yet verified.
Detailed preflight evidence is in
`artifacts/pi-audio-fallback-20261112/cloud-preflight-result.json`.

The Raspberry Pi retrieves the official digital Beggars Banquet recording and
orchestrates the API. Heavy source separation, transcription, alignment and
harmonic analysis run in the OpenAI hosted workspace. The PC is not a runtime
dependency. Responses hosted shell is an alternate transport for these agent
instructions; it does not invoke the saved dashboard agent ID.

## Gates

1. Test `gpt-6.1-sol` and `gpt-6-astra` with the same minimal Responses request.
   Save the response ID immediately, poll background execution, preserve errors
   and provider request IDs. Do not blindly repeat an uncertain POST.
2. Automatically upload the same fingerprinted album excerpt. Each model must
   execute the same supplied cloud audio probe. Check the actual tool result
   against the Pi's expected file fingerprint and sample count. A prose claim
   from the model is not a passing result. This gate verifies connectivity and
   decoding only, not musical timings.
3. Execute the same versioned analysis tools on the excerpt, with identical
   audio, lyric text, chord evidence, model revisions and resource limits. Do
   not supply the existing cue timestamps as alignment targets. Compare cue
   coverage, independent transcription anchors, alignment disagreement,
   harmonic-change evidence, invalid/missing outputs and unresolved passages.
4. Advance to the full recording only after real short-excerpt measurements
   return to the Pi and pass the importer. Analyse the full duration, including
   repeated lyrics, instrumental passages and the fade. Never extend a short
   test's verification label to the rest of the song.
5. Preserve the original song. Save a separate draft with per-item evidence,
   explicit uncertainty, exact recording identity and audio fingerprint. No
   blanket verified label if some cues remain estimates or unmeasured.

## Cost and quality comparison

Keep connection probes, package/model setup, shared numerical analysis and
model-specific review costs separate. Report the returned input, cached input,
output and reasoning token counts, elapsed wall time, retry count and artifact
validation outcome. Include failed attempts. Container charges are separate
from tokens. Do not present token-price estimates as an account invoice.

Both models start with the same reasoning effort. Reuse immutable audio features
and artifacts where possible; do not pay for source separation twice merely to
compare model interpretation. Both reviews receive the same evidence and prompt.
Do not treat agreement between two language models as independent audio proof.

A single short test can identify a working transport or a promising default. It
cannot establish a universal optimum or calibrated timing accuracy. Select a
default only after full-song coverage and validation are compared. Escalate
specific unresolved passages rather than repeatedly resending the full song,
transcript and large tool logs. Keep bulk measurements in artifacts and feed
models concise summaries with pointers to inspect the underlying data.

## Recording under test

- Artist: The Rolling Stones
- Album: Beggars Banquet
- Edition: official digital 50th Anniversary Edition; do not claim original
  1968 pressing speed.
- Reference: https://www.youtube.com/watch?v=uWepTCBBnLo
- Source audio SHA-256:
  `4749555b1f7d052f70402b19eb72ed12af30f706c940893043542b4d69aec0ea`
- Published identity evidence: https://www.abkco.com/store/beggars-banquet/
- Score evidence:
  https://images.alfred.com/downloads/rs-monthly/sympathy-for-the-devil.pdf

The cached reference was retrieved by the Pi without a manual upload. Reuse is
valid only after its fingerprint is checked. Source metadata establishes the
selected edition; the hash establishes which exact audio was measured.
