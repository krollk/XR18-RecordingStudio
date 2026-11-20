"""The requested research format. Unknown musical values remain unknown."""
import copy
import json
import math
from uuid import uuid4

from .storage import StudioError


DEFAULT_RECORDING = "Original album release"
REFERENCE_RECORDING = "Supplied audio reference"
FILE_RECORDING = "Supplied audio file"
MAX_SONG_LABEL_LENGTH = 240


def recording_label(value):
    if len(value) <= MAX_SONG_LABEL_LENGTH:
        return value
    title = value.split(";", 1)[0].strip()
    if 0 < len(title) <= MAX_SONG_LABEL_LENGTH:
        return title
    return value[:MAX_SONG_LABEL_LENGTH - 1].rstrip() + "…"

PROMPT = """Build a structured song map for the title, artist and optional recording detail appended by the app. Return one JSON object matching the app's schema.

- Resolve the recording first. By default use the earliest album release of the artist's original studio recording. Identify its album, year and duration. Only use a different performance or edit when explicitly requested in the optional recording detail. A remaster is acceptable only with evidence of the same performance, arrangement and duration; disclose it. Never silently substitute a single edit, compilation, live version or re-recording.

- Prefer the app's retrieved synced-lyrics evidence when it matches the resolved album recording. Select exactly one record by citing its exact URL. Preserve every supplied onset from its onset_group without rounding, shifting or adding lines. Explain the album/performance match, including a remaster and any catalogue duration rounding. Keep remix timings separate from original-mix timings. If none matches, research an alternative and leave unsupported values null.
- Prioritise usable basic research: original album identity, BPM, key, meter, named song sections and chord progression. Combine independent searches. When synced lyrics are supplied, spend searches on the missing musical information. A complete score is NOT a prerequisite for BPM, key, meter, section names or chord progression. Use recording-matched published charts and music catalogues; cite each source and distinguish a published estimate from an audio measurement. If sources disagree, choose the best recording match and report the alternatives; do not discard all the unrelated fields. Never infer major/minor mode from a bass root alone. Put a conventional label such as F major or B minor in song.key, or null if unsupported.
- Represent the supported performed form, including intro, numbered verses/choruses, instrumental passages and outro. Keep named sections even when exact boundaries or bar counts are unknown: leave those coordinates null. Do not collapse a supported verse/chorus structure into one whole-song container merely because no complete bar-counted score is accessible. Use a whole-song container only if the form itself could not be established, and report that missing field explicitly. Read all available chart coverage and expand only supported repeats. Do not invent section boundaries from equal spacing of lyric lines.
- Where supported, list section start/end seconds, contiguous one-based inclusive bar ranges and bar counts. Cite the score and page or measure landmarks supporting the count, including performed repeats and endings. A chart listing alone supplies no counts. Never calculate a count by rounding duration divided by a nominal bar length or treating a lyric onset as a downbeat. Navigation times calculated from sourced bar counts and BPM are estimates. Keep first_downbeat_seconds null without measurement and state how the estimated grid compares with the release duration.
- Keep one lyric row per sourced vocal onset, including repeats, even when text is unavailable. Set text to null if omitted. Number the rows from 1 in playback order. Keep each cue with its intended verse, chorus or other sung section, even if a pickup begins before the section.
- Use the sourced onset in start_seconds. Use cue_bar for the estimated phrase bar. Reserve start_bar and start_beat for the actual onset when supported. Leave end_seconds, exact onset positions and first_downbeat_seconds null unless the evidence establishes them.
- Include a chords array in every section. Each event contains chord (a conventional symbol), bar (SECTION-RELATIVE, starting at 1), beat (one-based click pulse), start_seconds, timing_basis, source_url and duration_beats. Use the published chart to establish the progression and its repeats, including instrumental passages and the outro. Emit changes only, not a duplicate chord every beat. Use timing_basis "transcription" only when a matching chart explicitly establishes those bar/beat positions; use "estimated" for a tempo-grid placement or an inferred beat within a bar. Leave unsupported coordinates null. Never derive chord changes from lyric line breaks, cue_bar or evenly spaced words. Cite the exact chart URL in sources; explain conflicts and uncovered sections. A progression without supported timing remains visible but must not claim synchronization. A null duration_beats sustains until the next change or section end. At the end of partial chart coverage, supply its supported duration in click pulses so the final chord does not falsely sustain into an unknown gap.
- Use empty lyric arrays for instrumental sections. In verification_notes report the selected release, source recording match, retained/expected vocal row count, missing sections, total bars, grid origin, and unresolved discrepancies. Identify only supported tempo and meter changes, not differences between publishers' tempo markings.

All timestamps are seconds from the start of the recording. Section starts are inclusive and ends are exclusive. Bar and beat numbers begin at 1. State whether the audio was checked."""


def obj(**properties):
    return {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False}


def array(items):
    return {"type": "array", "items": items}


TEXT = {"type": "string"}
NUMBER = {"type": ["number", "null"]}
INTEGER = {"type": ["integer", "null"]}
OPTIONAL_TEXT = {"type": ["string", "null"]}
LYRIC_LINE = obj(text=OPTIONAL_TEXT, start_seconds=NUMBER, end_seconds=NUMBER,
                 start_bar=INTEGER, start_beat=NUMBER, line_number={"type": "integer"}, cue_bar=INTEGER)
CHORD_EVENT = obj(chord=TEXT, bar=INTEGER, beat=NUMBER, start_seconds=NUMBER,
                  timing_basis={"type": "string", "enum": ["transcription", "estimated"]}, source_url=OPTIONAL_TEXT,
                  duration_beats=NUMBER)
SECTION = obj(name=TEXT, start_seconds=NUMBER, end_seconds=NUMBER,
              start_bar=INTEGER, end_bar=INTEGER, bar_count=INTEGER,
              lyrics=array(LYRIC_LINE), chords=array(CHORD_EVENT))
SCHEMA = obj(
    song=obj(title=TEXT, artist=TEXT, recording=TEXT, duration_seconds=NUMBER, bpm=NUMBER,
             key=OPTIONAL_TEXT, time_signature=OPTIONAL_TEXT, first_downbeat_seconds=NUMBER),
    sections=array(SECTION),
    timing_changes=array(obj(start_seconds=NUMBER, start_bar=INTEGER, bpm=NUMBER,
                             time_signature=OPTIONAL_TEXT, description=TEXT)),
    sources=array(obj(description=TEXT, url=TEXT)), verification_notes=array(TEXT),
)


def research_input(payload):
    from .song_reference import canonical_audio_url
    reference=canonical_audio_url(payload.get('audio_reference_url',''))
    uploaded = payload.get('upload_id')
    if uploaded is not None:
        from .song_reference_upload import upload_id
        upload_id(uploaded)
        if reference:
            raise StudioError('Choose an audio file or a reference URL.', 400)
        if type(payload.get('allow_cloud_audio', False)) is not bool:
            raise StudioError('Choose whether to send the file for cloud analysis.', 400)
    result = {}
    for field in ("title", "artist", "recording"):
        value = payload.get(field, "" if field == "recording" else None)
        if field == "recording" and isinstance(value, str) and not value.strip():
            value = FILE_RECORDING if uploaded else REFERENCE_RECORDING if reference else DEFAULT_RECORDING
        if not isinstance(value, str) or not 1 <= len(value.strip()) <= MAX_SONG_LABEL_LENGTH or any(ord(c) < 32 for c in value):
            raise StudioError("Enter a title and artist (1–240 characters each). Recording detail is optional, up to 240 characters.", 400)
        result[field] = value.strip()
    if reference:result['audio_reference_url']=reference
    if uploaded:
        result.update(upload_id=uploaded,allow_cloud_audio=payload.get('allow_cloud_audio',False))
    return result


def validate_shape(value, schema=SCHEMA, *, allow_legacy_lyrics=False):
    """Check the wire shape as well as the provider's strict schema promise."""
    kind = schema["type"]
    if isinstance(kind, list):
        if value is None and "null" in kind: return
        kind = kind[0]
    valid = ((kind == "object" and isinstance(value, dict)) or
             (kind == "array" and isinstance(value, list)) or
             (kind == "string" and isinstance(value, str)) or
             (kind == "number" and type(value) in (int, float)) or
             (kind == "integer" and type(value) is int))
    if not valid: raise StudioError("The song map has an invalid JSON field type. Nothing was saved.", 400)
    if kind == "number" and not math.isfinite(value):
        raise StudioError("The song map contains a non-finite number.", 400)
    if "enum" in schema and value not in schema["enum"]:
        raise StudioError("The song map has an unsupported field value.", 400)
    if kind == "object":
        properties = schema["properties"]
        expected = set(properties)
        # Legacy imports predate the two cue metadata fields. Provider responses still use the full schema.
        if allow_legacy_lyrics and schema is LYRIC_LINE and set(value) == expected - {"line_number", "cue_bar"}:
            expected = set(value)
        if allow_legacy_lyrics and schema is SECTION and set(value) == expected - {"chords"}:
            expected = set(value)
        if allow_legacy_lyrics and schema is CHORD_EVENT and set(value) == expected - {"duration_beats"}:
            expected = set(value)
        if set(value) != expected:
            raise StudioError("The song map is missing fields or uses an unsupported format. Nothing was saved.", 400)
        for key, entry in value.items():
            validate_shape(entry, properties[key], allow_legacy_lyrics=allow_legacy_lyrics)
    elif kind == "array":
        if len(value) > 512: raise StudioError("The song map contains too many entries.", 400)
        for entry in value:
            validate_shape(entry, schema["items"], allow_legacy_lyrics=allow_legacy_lyrics)
    elif kind == "string" and len(value) > 16000:
        raise StudioError("A song-map text field is too long.", 400)


def to_song(source, *, allow_legacy_lyrics=True):
    validate_shape(source, allow_legacy_lyrics=allow_legacy_lyrics)
    if len(json.dumps(source, allow_nan=False).encode()) > 256*1024:
        raise StudioError("The song map is too large.", 400)
    song = copy.deepcopy(source["song"])
    song["recording"] = recording_label(song["recording"])
    sections = [{**copy.deepcopy(s), "id": uuid4().hex, "bars": s["bar_count"],
                 "spoken_label": "", "bpm": None, "meter": None} for s in source["sections"]]
    # A source timing change carries forward until the next change. The editor
    # uses section-only overrides, so explicitly materialize that effective state.
    changes = source["timing_changes"]
    unresolved = []
    structure_notes = []
    next_bar = 1
    for section in source["sections"]:
        count = section["bar_count"]
        start, end = section["start_bar"], section["end_bar"]
        if start is not None and next_bar is not None and start != next_bar:
            structure_notes.append(f"{section['name']}: source start bar {start} conflicts with the ordered bar lengths (expected {next_bar}).")
        if start is not None and end is not None and count is not None and end-start+1 != count:
            structure_notes.append(f"{section['name']}: source start/end bars disagree with its bar count.")
        next_bar = next_bar+count if next_bar is not None and count is not None else None
    effective_bpm, effective_meter = song["bpm"], song["time_signature"]
    for section in sections:
        for change in changes:
            if change["start_bar"] is not None and change["start_bar"] == section["start_bar"]:
                if change["bpm"] is not None: effective_bpm = change["bpm"]
                if change["time_signature"] is not None: effective_meter = change["time_signature"]
        section["bpm"] = effective_bpm if effective_bpm != song["bpm"] else None
        section["meter"] = effective_meter if effective_meter != song["time_signature"] else None
    for change in changes:
        if change["start_bar"] is None or not any(s["start_bar"] == change["start_bar"] for s in sections):
            unresolved.append(copy.deepcopy(change))
    return {**song, "id": uuid4().hex, "meter": song.pop("time_signature"), "pulse": "dotted",
            "arrangement": {"sections": sections, "cues": []},
            "sources": copy.deepcopy(source["sources"]), "verification_notes": copy.deepcopy(source["verification_notes"]),
            "source_map": copy.deepcopy(source), "unresolved_timing_changes": unresolved,
            "unresolved_structure": structure_notes}
