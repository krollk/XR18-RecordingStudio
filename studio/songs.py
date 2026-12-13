"""Saved arrangements and immutable, prepared USB 17/18 playback sessions."""
import asyncio
from array import array
import copy
import contextlib
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import threading
from uuid import uuid4
import wave

from .edits import Document, EditConflict, UnconfirmedSongSave
from .song_map import to_song
from .storage import StudioError, atomic_json, utcnow

METERS = ("2/4", "3/4", "4/4", "5/4", "7/4", "6/8", "7/8", "9/8", "12/8")
MIN_BPM, MAX_BPM = 30, 300
MAX_SONG_BYTES = 256 * 1024

# Keep the source comparison fields used by section-timing-warnings.ts.
CATALOG_TIMING_FIELDS = {
    'lyrics': ('text', 'line_number', 'start_seconds', 'end_seconds', 'start_bar', 'start_beat'),
    'chords': ('chord', 'bar', 'beat', 'start_seconds', 'duration_beats', 'timing_basis'),
}


async def song_file_io(operation, *args):
    """Finish a worker's file access before cancellation can close or remove it."""
    task = asyncio.create_task(asyncio.to_thread(operation, *args))
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await task
        raise


async def wait_for_capture(studio, budget=None):
    """Pause background work without holding transport locks or spending its timeout."""
    if not studio.capture_protected:
        return
    if budget is not None:
        remaining = budget.when() - asyncio.get_running_loop().time()
        budget.reschedule(None)
    try:
        while studio.capture_protected:
            await asyncio.sleep(.25)
    finally:
        if budget is not None:
            budget.reschedule(asyncio.get_running_loop().time() + remaining)


def _catalog_fields(row, fields):
    return {key: row[key] for key in fields if key in row}


def _catalog_timing_row(row, fields):
    brief = _catalog_fields(row, (*fields, 'repair_position'))
    review = row.get('timing_review') or {}
    if review.get('status') == 'unresolved':
        brief['timing_review'] = review
    return brief


def _catalog_timing_evidence(song, item):
    quality = song.get('audio_quality') or {}
    source_map = song.get('source_map')
    source = source_map.get('sections') if isinstance(source_map, dict) else None
    if not isinstance(source, list):
        return
    lanes = {}
    measurements = {}
    for lane, key in (('lyrics', 'lyric_measurements'), ('chords', 'chord_measurements')):
        rows = quality.get(key)
        flagged = [_catalog_fields(row, ('index', 'status')) for row in rows
                   if isinstance(row, dict) and row.get('status') in ('needs_review', 'unmeasured')
                   ] if isinstance(rows, list) else []
        if flagged:
            lanes[lane] = CATALOG_TIMING_FIELDS[lane]
            measurements[key] = flagged
    if not lanes:
        return

    sections = []
    for original in source:
        if not isinstance(original, dict):
            sections.append(None)
            continue
        brief = _catalog_fields(original, ('name', 'bar_count', 'start_bar', 'start_seconds'))
        for lane, fields in lanes.items():
            rows = original.get(lane)
            if isinstance(rows, list):
                brief[lane] = [_catalog_fields(row, fields) if isinstance(row, dict) else None for row in rows]
        sections.append(brief)
    item['source_map'] = {'sections': sections}
    item['audio_quality'] = measurements


def whole(value, low=1, high=10000):
    return type(value) is int and low <= value <= high


def tempo(value):
    return type(value) in (int, float) and math.isfinite(value) and MIN_BPM <= value <= MAX_BPM


def count_in(value):
    if value is None: return 4
    if type(value) is int and value in (0, 1, 2, 4): return value
    if isinstance(value, str):
        label = value.strip().lower().replace("count-in", "").replace("count in", "").strip()
        if label in ("off", "none", "no", "disabled", "0"): return 0
        match = re.fullmatch(r"(1|2|4)(?:\s+bars?)?", label)
        if match: return int(match[1])
    raise StudioError("Count-in must be Off, 1, 2 or 4 bars.", 400)


def beats(meter, pulse="dotted"):
    top, bottom = map(int, meter.split("/"))
    return top // 3 if bottom == 8 and top in (6, 9, 12) and pulse == "dotted" else top


def issues(song):
    errors = []
    if not tempo(song.get("bpm")): errors.append("Set a verified base tempo between 30 and 300 BPM.")
    if song.get("meter") not in METERS: errors.append("Choose a supported base time signature.")
    arrangement = song.get("arrangement")
    if arrangement is None: return errors
    if not arrangement["sections"]: errors.append("Add at least one section, or remove the arrangement for an ordinary click.")
    ids, start, known = {}, 1, True
    for index, section in enumerate(arrangement["sections"]):
        label = f"Section {index+1} ({section['name'] or 'unnamed'})"
        if section["id"] in ids: errors.append(label + ": duplicate section ID.")
        ids[section["id"]] = section
        if not section["name"].strip(): errors.append(label + ": enter a name.")
        if not whole(section.get("bars")):
            errors.append(label + ": enter a positive whole-bar length (maximum 10,000).")
            known = False
        if section.get("bpm") is not None and not tempo(section["bpm"]): errors.append(label + ": invalid tempo override.")
        if section.get("meter") is not None and section["meter"] not in METERS: errors.append(label + ": unsupported meter override.")
        if known: start += section["bars"]
    if start > 100001: errors.append("Use at most 100,000 song bars.")
    occupied, cue_ids = set(), set()
    for cue in arrangement["cues"]:
        section = ids.get(cue["section_id"])
        if cue["id"] in cue_ids: errors.append("Custom cues must have unique IDs.")
        cue_ids.add(cue["id"])
        if not section or not whole(cue.get("bar")) or not whole(section.get("bars")) or cue["bar"] > section["bars"]:
            errors.append(f"Cue ‘{cue['text']}’ lies outside its section. Move it or extend the section.")
        key = (cue["section_id"], cue.get("bar"))
        if key in occupied: errors.append("Only one custom spoken cue can occupy a section bar.")
        occupied.add(key)
        if not cue["text"].strip(): errors.append("Enter text for each custom cue.")
    if song.get("unresolved_timing_changes"):
        errors.append("Review imported tempo/meter changes: some do not fall on a known section boundary. Split sections and apply them before marking them reviewed.")
    if song.get("unresolved_structure"):
        errors.append("Review conflicting source bar positions before playback. Correct the section lengths and mark the source conflicts reviewed.")
    return errors


def check_record(song):
    """Validate container shape, retaining unknown/invalid musical values for review."""
    if not isinstance(song, dict): raise StudioError("Each song must be an object.", 400)
    from .reference_stems import validate_binding
    from .song_map import MAX_SONG_LABEL_LENGTH
    validate_binding(song.get('_reference_stems'))
    song.setdefault("pulse", "dotted")
    for field in ("id", "title", "artist", "recording"):
        if not isinstance(song.get(field), str) or len(song[field]) > MAX_SONG_LABEL_LENGTH:
            raise StudioError("Songs need an ID, title, artist and recording version.", 400)
    if not song["id"] or not song["title"].strip(): raise StudioError("Give the song a title.", 400)
    if song.get("pulse", "dotted") not in ("dotted", "written"): raise StudioError("Invalid click pulse.", 400)
    for field in ("bpm", "duration_seconds", "first_downbeat_seconds"):
        if song.get(field) is not None and (type(song[field]) not in (int, float) or not math.isfinite(song[field])):
            raise StudioError("Numeric song fields must be numbers or null.", 400)
    for field in ("meter", "key"):
        if song.get(field) is not None and (not isinstance(song[field], str) or len(song[field]) > 80):
            raise StudioError("Invalid song text field.", 400)
    notes = song.get("verification_notes", [])
    if not isinstance(notes, list) or len(notes)>512 or any(not isinstance(n, str) or len(n)>16000 for n in notes):
        raise StudioError("Verification notes must be an array of text.", 400)
    if not isinstance(song.get("unresolved_structure", []), list) or any(not isinstance(n, str) for n in song.get("unresolved_structure", [])):
        raise StudioError("Source structure conflicts must be an array of text.", 400)
    if not isinstance(song.get("unresolved_timing_changes", []), list): raise StudioError("Timing changes must be an array.", 400)
    sources = song.get("sources", [])
    if not isinstance(sources, list) or len(sources)>512 or any(not isinstance(s, dict) or
            any(not isinstance(s.get(f), str) or len(s[f])>2048 for f in ("description", "url")) for s in sources):
        raise StudioError("Sources need a description and URL.", 400)
    arrangement = song.get("arrangement")
    if arrangement is not None:
        if not isinstance(arrangement, dict) or not isinstance(arrangement.get("sections"), list) or not isinstance(arrangement.get("cues"), list):
            raise StudioError("Arrangement needs section and cue arrays.", 400)
        if len(arrangement["sections"]) > 128 or len(arrangement["cues"]) > 256:
            raise StudioError("Use at most 128 sections and 256 custom cues.", 400)
        for section in arrangement["sections"]:
            if not isinstance(section, dict): raise StudioError("Invalid section record.", 400)
            section.setdefault("lyrics", [])
            section.setdefault("spoken_label", "")
            for field in ("id", "name", "spoken_label"):
                value = section.get(field, "" if field == "spoken_label" else None)
                if not isinstance(value, str) or len(value) > 120 or (field == "id" and not value):
                    raise StudioError("Section IDs and labels must be text, up to 120 characters.", 400)
            for field in ("bars", "bpm"):
                value = section.get(field)
                if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
                    raise StudioError("Section lengths and tempos must be numbers or null.", 400)
            if section.get("meter") is not None and not isinstance(section["meter"], str): raise StudioError("Invalid section meter.", 400)
            chords = section.get("chords", [])
            if not isinstance(chords, list) or len(chords) > 512:
                raise StudioError("Use at most 512 chord changes per section.", 400)
            for chord in chords:
                duration = chord.get("duration_beats") if isinstance(chord, dict) else None
                if duration is not None and (type(duration) not in (int, float) or not math.isfinite(duration) or duration <= 0):
                    raise StudioError("Chord duration must be positive click beats or unknown.", 400)
                if not isinstance(chord, dict) or not isinstance(chord.get("chord"), str) or not 1 <= len(chord["chord"].strip()) <= 32:
                    raise StudioError("Chord changes need a symbol of 1–32 characters.", 400)
                if chord.get("timing_basis") not in ("transcription", "estimated"):
                    raise StudioError("Chord changes need their timing basis.", 400)
                if chord.get("bar") is not None and not whole(chord["bar"]):
                    raise StudioError("Chord bars must be positive section-relative whole numbers.", 400)
                for field, minimum in (("beat", 1), ("start_seconds", 0)):
                    value = chord.get(field)
                    if value is not None and (type(value) not in (int, float) or not math.isfinite(value) or value < minimum):
                        raise StudioError("Chord timing must be a valid beat or recording timestamp.", 400)
                url = chord.get("source_url")
                if url is not None and (not isinstance(url, str) or len(url) > 2048):
                    raise StudioError("Invalid chord source URL.", 400)
            lines = section.get("lyrics", [])
            if not isinstance(lines, list) or len(lines) > 512:
                raise StudioError("Invalid lyric lines.", 400)
            for line in lines:
                if not isinstance(line, dict) or "text" not in line:
                    raise StudioError("Invalid lyric line.", 400)
                text = line["text"]
                if text is not None and (not isinstance(text, str) or len(text) > 4000):
                    raise StudioError("Lyric text must be text or null.", 400)
                for field in ("line_number", "cue_bar"):
                    value = line.get(field)
                    if value is not None and (type(value) is not int or value < 1):
                        raise StudioError("Lyric line numbers and cue bars must be positive whole numbers.", 400)
                for field in ("start_seconds", "end_seconds", "start_bar", "start_beat"):
                    value = line.get(field)
                    if value is not None and (type(value) not in (int, float) or not math.isfinite(value)):
                        raise StudioError("Lyric timings must be numbers or null.", 400)
            for item in lines + section.get('chords', []):
                position = item.get('repair_position')
                if position is not None:
                    if not isinstance(position, dict) or set(position) != {'start', 'end'}:
                        raise StudioError('Invalid repaired timing position.', 400)
                    if any(v is not None and (type(v) not in (int, float) or not math.isfinite(v) or abs(v)>10000) for v in position.values()):
                        raise StudioError('Repaired timing positions must be finite numbers or null.', 400)
                review = item.get('timing_review')
                if review is not None and (not isinstance(review, dict) or review.get('status') not in ('proposed', 'unresolved') or
                    not isinstance(review.get('reasons'), list) or not all(isinstance(r, str) and len(r)<=2000 for r in review['reasons'])):
                    raise StudioError('Invalid timing review.', 400)
        for cue in arrangement["cues"]:
            if not isinstance(cue, dict) or any(not isinstance(cue.get(field), str) or not 1 <= len(cue[field]) <= 120 for field in ("id", "section_id", "text")):
                raise StudioError("Cues need an ID, section ID and text (up to 120 characters).", 400)
            if cue.get("bar") is not None and type(cue["bar"]) is not int: raise StudioError("Cue bars must be whole numbers.", 400)
    try: encoded = json.dumps(song, allow_nan=False).encode()
    except (ValueError, TypeError): raise StudioError("Invalid song JSON.", 400) from None
    if len(encoded) > MAX_SONG_BYTES: raise StudioError("This song exceeds the 256 KB limit.", 400)
    return song


class SpeechCache:
    def __init__(self, directory, piper_root=Path('/opt/xr18-studio/piper')):
        self.directory = directory
        self.piper_root = Path(piper_root)

    @staticmethod
    def trim(path):
        """Remove synthesis padding, retaining consonants and a short release tail."""
        with wave.open(str(path), 'rb') as audio:
            params = audio.getparams()
            if audio.getnchannels() != 1 or audio.getsampwidth() != 2:
                raise wave.Error('Speech must be mono 16-bit PCM')
            samples = array('h', audio.readframes(audio.getnframes()))
        if sys.byteorder != 'little': samples.byteswap()
        peak = max(map(abs, samples), default=0)
        if peak < 32: raise wave.Error('Speech is silent')
        threshold = max(32, peak * .003)
        first = next(i for i, value in enumerate(samples) if abs(value) >= threshold)
        last = len(samples)-next(i for i, value in enumerate(reversed(samples)) if abs(value) >= threshold)
        samples = samples[max(0, first-int(params.framerate*.008)):min(len(samples), last+int(params.framerate*.03))]
        if sys.byteorder != 'little': samples.byteswap()
        with wave.open(str(path), 'wb') as audio:
            audio.setparams(params)
            audio.writeframes(samples.tobytes())

    def prepare(self, phrases, rate):
        warnings, clips = [], {}
        binary, ffmpeg = shutil.which("espeak-ng"), shutil.which("ffmpeg")
        interpreter = self.piper_root/'bin/python'
        model = self.piper_root/'voices/en_GB-alba-medium.onnx'
        neural = interpreter.is_file() and model.is_file() and Path(str(model)+'.json').is_file()
        if not ffmpeg or not (neural or binary):
            return clips, ["Offline English speech is unavailable. Install Piper and ffmpeg on the Pi; clicking remains available."]
        if not neural:
            warnings.append('Piper voice is unavailable; using the basic offline voice.')
        self.directory.mkdir(mode=0o700, parents=True, exist_ok=True)
        deadline = time.monotonic()+150
        cache_bytes = sum(path.stat().st_size for path in self.directory.glob("*.wav") if path.is_file())
        with tempfile.TemporaryDirectory(dir=self.directory) as temporary:
            root = Path(temporary)
            voice_version = f'alba:0.82:counts0.45:trim2:{model.stat().st_mtime_ns}' if neural else 'en-gb:180:v1'
            targets = {text: self.directory/(hashlib.sha256((f'{voice_version}:{rate}:'+text).encode()).hexdigest()+'.wav') for text in sorted(set(phrases))}
            raw = {text: root/f'{i}.wav' for i, text in enumerate(targets)}
            pending = [{'text': text, 'path': str(raw[text])} for text, target in targets.items() if not target.exists()]
            if neural and pending and cache_bytes <= 100*1024*1024:
                try:
                    subprocess.run([str(interpreter), str(Path(__file__).with_name('piper_worker.py'))],
                                   input=json.dumps({'model':str(model), 'items':pending}).encode(),
                                   check=True, capture_output=True, timeout=140)
                except (OSError, subprocess.SubprocessError):
                    warnings.append('Piper could not prepare every cue. Available clips and clicking remain usable.')
            for text in sorted(set(phrases)):
                target = targets[text]
                try:
                    if not target.exists():
                        if time.monotonic() > deadline or cache_bytes > 100*1024*1024:
                            warnings.append("Speech preparation reached its time or cache limit. Remaining phrases were omitted.")
                            break
                        if not neural:
                            (root / "text.txt").write_text(text, encoding="utf-8")
                            subprocess.run([binary, "-v", "en-gb", "-s", "180", "-f", str(root/"text.txt"), "-w", str(raw[text])],
                                           check=True, capture_output=True, timeout=8)
                        subprocess.run([ffmpeg, "-v", "error", "-nostdin", "-y", "-i", str(raw[text]),
                                        "-ar", str(rate), "-ac", "1", "-c:a", "pcm_s16le", str(root/"ready.wav")],
                                       check=True, capture_output=True, timeout=8)
                        if neural: self.trim(root/'ready.wav')
                        (root/"ready.wav").replace(target)
                        cache_bytes += target.stat().st_size
                    with wave.open(str(target)) as audio:
                        duration = audio.getnframes()/audio.getframerate()
                    clips[text] = {"path": str(target), "seconds": duration}
                except (OSError, subprocess.SubprocessError, wave.Error):
                    warnings.append(f"Speech unavailable for ‘{text}’; its click and visual position remain available.")
        return clips, warnings



class Songs:
    def __init__(self, studio):
        self.studio = studio
        self.document = Document(studio.storage.root/".songs.json", {"version": 1, "songs": []}, studio.storage.safe, max_bytes=4*1024*1024)
        self.speech = SpeechCache(studio.config.routing_backup.parent/"song-speech")
        self.prepared = {}
        self.reference_start_requests = {}
        self.preparing = False
        self.session = None
        self._read_lock = threading.RLock()
        self._read_cache = None
        self._read_identity = None
        self._catalog_cache = None
        self.io_lock = asyncio.Lock()
        self.capture = None
        from .song_reference_transport import ReferenceTransport
        self.reference = ReferenceTransport(self)
        from .playback_words import WordArchives
        self.word_archives = WordArchives(studio.config.routing_backup.parent)
        from .timing_repair import TimingRepair
        self.timing_repair = TimingRepair(self)
        from .song_versions import SongVersions
        self.versions = SongVersions(self)
        from .stem_jobs import StemJobs
        self.stems = StemJobs(self)

    def read(self):
        with self._read_lock:
            return copy.deepcopy(self._read_current())

    def require_processing(self):
        if self.studio.capture_protected:
            raise StudioError("Stop recording or disarm before processing songs. Keep your draft and try again.", 409)

    def check_library_drive(self):
        try:
            self.studio.storage.check()
        except (OSError, StudioError) as error:
            raise StudioError(f"Song library unavailable. Check the recording drive. {error}", 503) from error

    def _read_current(self):
        self.check_library_drive()
        identity = self.document.identity()
        if self._read_cache is None or identity != self._read_identity:
            self._catalog_cache = None
            result = self.document.read()
            # A drive detached during the read looks like a new, empty document.
            self.check_library_drive()
            value = result.pop("value")
            result = {**value, **result, "issues": {s["id"]: issues(check_record(s)) for s in value["songs"]}}
            if self.document.identity() == identity:
                self._read_identity, self._read_cache = identity, result
            return result
        return self._read_cache

    def _song_from_snapshot(self, current, identifier):
        song = next((song for song in current['songs'] if song['id'] == identifier), None)
        if song is None: raise StudioError('This song is no longer in the library.', 404)
        return copy.deepcopy(song)

    def saved_song(self, identifier):
        with self._read_lock:
            return self._song_from_snapshot(self._read_current(), identifier)

    def read_song(self, identifier, catalog_revision):
        with self._read_lock:
            current = self._read_current()
            result = {'song': self._song_from_snapshot(current, identifier), 'revision': current['revision']}
            if catalog_revision != current['revision']:
                result['catalog'] = self._catalog_snapshot(current)
            return result

    def catalog(self):
        with self._read_lock:
            return self._catalog_snapshot(self._read_current())

    def showtime_sources(self, pack_ids=()):
        with self._read_lock:
            sources = []
            for song in self._read_current()['songs']:
                if song['id'] in pack_ids:
                    # A private snapshot for checking the pack signature. Only listing fields go on the wire.
                    sources.append(copy.deepcopy(song))
                    continue
                row = {key: song[key] for key in ('id', 'title', 'artist', 'bpm', 'meter') if key in song}
                quality = song.get('audio_quality')
                if isinstance(quality, dict):
                    quality = {'source_manifest': quality.get('source_manifest')}
                row['audio_quality'] = copy.deepcopy(quality)
                row['_reference_stems'] = copy.deepcopy(song.get('_reference_stems'))
                sources.append(row)
            return sources

    def _catalog_snapshot(self, current):
        from .timing_timeline import lane_accepted
        if self._catalog_cache is None:
            result = {key: value for key, value in current.items() if key not in ('history', 'songs')}
            result['songs'] = []
            for song in current['songs']:
                item = {key: song[key] for key in ('id', 'title', 'artist', 'recording', 'bpm', 'key', 'meter',
                    'pulse', 'first_downbeat_seconds') if key in song}
                item.update(_catalog=True, arrangement=None)
                unassigned = song.get('unplaced_lyrics')
                if isinstance(unassigned, list) and any(
                    isinstance(row, dict) and isinstance(row.get('text'), str) and row['text'].strip()
                    for row in unassigned
                ):
                    item['_has_unassigned_lyrics'] = True
                if song.get('arrangement'):
                    sections = []
                    for section in song['arrangement']['sections']:
                        brief = {key: section[key] for key in ('id', 'name', 'spoken_label', 'bars', 'bpm', 'meter',
                            'start_bar', 'bar_count', 'start_seconds', 'end_seconds') if key in section}
                        for lane, fields in CATALOG_TIMING_FIELDS.items():
                            brief[lane] = [_catalog_timing_row(row, fields) for row in section.get(lane, [])]
                        accepted = [lane for lane in CATALOG_TIMING_FIELDS if lane_accepted(song, section, lane)]
                        if accepted:
                            brief['_timing_accepted'] = accepted
                        sections.append(brief)
                    item['arrangement'] = {'sections': sections, 'cues': []}
                    _catalog_timing_evidence(song, item)
                result['songs'].append(item)
            self._catalog_cache = result
        return self._with_reference_audio(copy.deepcopy(self._catalog_cache), current['songs'])

    def _with_reference_audio(self, result, songs):
        from .reference_stems import load as load_stems

        store = self.reference.store
        availability = {}
        for song in songs:
            status = 'missing'
            try:
                folder, _ = store.asset(song)
                if self.studio.storage.safe(folder / 'reference.webm').is_file():
                    status = 'reference'
                    if load_stems(store, song, playback_only=True):
                        status = 'stems'
            except (StudioError, OSError):
                pass
            availability[song['id']] = status
        result['reference_audio'] = availability
        return result

    def _read_with_reference_audio(self):
        result = self.read()
        return self._with_reference_audio(result, result['songs'])

    def brief(self):
        if not self.session: return None
        return {"run_id": self.session["run_id"], "song_id": self.session["song"]["id"],
                "reference": self.session.get('reference', False), "bypass_section_bpm": self.session.get("bypass_section_bpm", False),
                **({"timeline_preview": True} if self.session.get('timeline_preview') else {}),
                "title": self.session["song"]["title"], "capture": self.session["capture"], "preview": self.session.get('preview', False), "warnings": self.session["warnings"],
                "click_enabled": self.session.get('click_enabled'), "voice_enabled": self.session.get('voice_enabled'),
                "stop_at_end": self.session.get('stop_at_end', False), "record_tail_seconds": self.session.get('record_tail_seconds', 5)}

    def remember_reference_start(self, request_id):
        """Claim or cancel a reference start on the service event loop."""
        if not isinstance(request_id, str) or not re.fullmatch(r"[a-f0-9-]{36}", request_id):
            raise StudioError("Invalid reference start identifier.", 400)
        now = time.monotonic()
        self.reference_start_requests = {
            key: expires for key, expires in self.reference_start_requests.items() if expires > now
        }
        if request_id in self.reference_start_requests:
            return False
        if len(self.reference_start_requests) >= 1024:
            raise StudioError("Too many recent reference starts. Try again later.", 429)
        self.reference_start_requests[request_id] = now + 900
        return True

    def playback_metadata(self, song):
        saved = next((item for item in self.read()['songs'] if item['id'] == song['id']), None)
        # Ignore obsolete offsets preserved in older library records.
        def arrangement_version(value):
            return {key: item for key, item in value.items() if key != 'lyric_offset_ms'}
        return {
            "draft": saved is None or arrangement_version(saved) != arrangement_version(song),
        }

    def playback_arrangement(self, song, alignment=None):
        from .playback_words import playback_arrangement
        return playback_arrangement(song, self.reference.store, self.word_archives, alignment)

    def save(self, payload):
        self.check_library_drive()
        current = self.document.read()
        if payload.get('revision') != current['revision']:
            raise EditConflict()
        previous={s['id']:s for s in current['value']['songs']}
        self.studio.storage.safe(self.studio.storage.root).mkdir(exist_ok=True)
        action = payload.get("action", "save")
        if action in ("undo", "redo"):
            committed = self.versions.commit(current, action=action)
        else:
            songs = payload.get("songs")
            if not isinstance(songs, list) or len(songs) > 500: raise StudioError("Use up to 500 songs.", 400)
            if any(isinstance(song, dict) and song.get('_catalog') for song in songs):
                raise StudioError('Load the full song library before saving.', 409)
            for song in songs:
                check_record(song)
                # Stem bindings are server-owned. A browser opened before a
                # split completed must not erase it with its next chart save.
                old = previous.get(song['id'], {})
                old_sha = (old.get('audio_quality') or {}).get('source_manifest', {}).get('audio_sha256')
                new_sha = (song.get('audio_quality') or {}).get('source_manifest', {}).get('audio_sha256')
                if old_sha == new_sha and old.get('_reference_stems'):
                    song['_reference_stems'] = copy.deepcopy(old['_reference_stems'])
                else:
                    song.pop('_reference_stems', None)
                workspace = previous.get(song['id'], {}).get('_reference_workspace')
                if workspace:
                    song['_reference_workspace'] = workspace
                else:
                    song.pop('_reference_workspace', None)
            if len({s["id"] for s in songs}) != len(songs): raise StudioError("Song IDs must be unique.", 400)
            from .timing_health import geometry, invalidate
            from .reference_recovery import before_save, stage
            index = self.versions.begin(current)
            for song in songs:
                old = previous.get(song['id'])
                if old is not None:
                    planned = before_save(self, current, old, song)
                    fixed = planned[2] if planned else ()
                    cleared = invalidate(old, song, fixed)
                    if cleared or geometry(old) != geometry(song) or any(
                            old.get(key) != song.get(key) for key in ('bpm', 'meter', 'pulse')):
                        self.versions.stage(index, old, 'recovery', at=utcnow(), reason='Before timing change')
                    if planned:
                        stage(self, song, planned)
            committed = self.versions.commit({**current, 'value': {'version': 1, 'songs': songs}}, index=index)
        result = self.read()
        if result["revision"] != committed["revision"] or result["songs"] != committed["value"]["songs"]:
            raise UnconfirmedSongSave()
        from .reference_song_save import preserve
        for song in result['songs']:
            if song['id'] in previous:preserve(self.reference.store,previous[song['id']],song)
            if self.studio.state == 'idle' and song != previous.get(song['id']):
                # The arrangement has already committed. Timeline open can retry map preparation.
                with contextlib.suppress(StudioError, OSError):
                    self.reference.store.prepare_research_grid(song)
        return result

    async def command(self, payload, *, showtime_guard=None, showtime_prepared=None):
        action = payload.get("action", "read")
        if action == 'lyric-offset':
            raise StudioError('Song-wide lyric timing offsets have been retired.', 410)
        if isinstance(action, str) and action.startswith('timing-repair-'):
            return await self.timing_repair.command(payload)
        if isinstance(action, str) and action.startswith('reference-'):
            return await self.reference.command(payload, showtime_guard=showtime_guard, showtime_prepared=showtime_prepared)
        if action in ('version-list', 'version-preview', 'version-major', 'version-restore', 'version-lyric-duplicate'):
            # Even listing may import a legacy journal and publish archive heads.
            self.require_processing()
            async with self.studio.lock:
                self.require_processing()
                if self.studio.state in ('backing-up', 'maintenance'):
                    raise StudioError('Wait for maintenance to finish.')
                if action in ('version-restore', 'version-lyric-duplicate') or (action == 'version-major' and payload.get('full_audio_review') is True):
                    self.studio._require_idle()
                async with self.io_lock:
                    try:
                        return await asyncio.to_thread(self.versions.command, payload)
                    except OSError as error:
                        raise StudioError('Song version storage could not be read or written.', 503) from error
        if action == "read":
            async with self.io_lock:
                read = self.catalog if payload.get('view') == 'catalog' else self._read_with_reference_audio
                return await asyncio.to_thread(read)
        if action == "read-song":
            identifier = payload.get('song_id')
            if not isinstance(identifier, str) or not identifier:
                raise StudioError('Choose a saved song.', 400)
            async with self.io_lock:
                return await asyncio.to_thread(self.read_song, identifier, payload.get('catalog_revision'))
        if action == "session": return copy.deepcopy(self.session)
        if action == 'playback-arrangement':
            song = check_record(payload.get('song'))
            return await asyncio.to_thread(self.playback_arrangement, song, payload.get('alignment'))
        if action == "transport-recover":
            async with self.studio.lock:
                # A reply can disappear before or after the start reaches the Pi.
                # Retire the attempted start before reporting that a retry is safe.
                token, request_id = payload.get("token"), payload.get("reference_request_id")
                if isinstance(token, str):
                    self.prepared.pop(token, None)
                if request_id is not None:
                    self.remember_reference_start(request_id)
                return self.studio.snapshot(display=True)
        if action == "save-recover":
            from .reference_recovery import before_save, restore_lanes
            from .timing_health import invalidate
            async with self.io_lock:
                def recover_save():
                    # Compare one stable revision without holding Stop behind a drive read.
                    identity = self.document.identity()
                    library = self.read()
                    expected = check_record(copy.deepcopy(payload.get("song")))
                    if payload.get("original") is not None:
                        original = check_record(copy.deepcopy(payload["original"]))
                        planned = before_save(self, self.document.read(), original, expected)
                        invalidate(original, expected, planned[2] if planned else ())
                        if planned:
                            restore_lanes(expected, planned[4], planned[2])
                    saved = next((song for song in library["songs"] if song["id"] == expected["id"]), None)
                    if saved:
                        expected["_reference_workspace"] = saved.get("_reference_workspace")
                        expected["_reference_stems"] = saved.get("_reference_stems")
                        saved = {**saved, "_reference_workspace": saved.get("_reference_workspace"),
                                 "_reference_stems": saved.get("_reference_stems")}
                    if self.document.identity() != identity:
                        raise UnconfirmedSongSave()
                    return {"library": library, "saved": saved == expected}
                return await asyncio.to_thread(recover_save)
        if action == "map": return {"song": to_song(payload.get("source_map"))}
        if action == "import":
            document = payload.get("document")
            if not isinstance(document, dict): raise StudioError("Import a song-map or version 1 song-library JSON object.", 400)
            if "song" in document and "sections" in document:
                songs = [to_song(document)]
            elif document.get("version") == 1 and isinstance(document.get("songs"), list):
                songs = document["songs"]
            else: raise StudioError("Unsupported song-library version or song-map format.", 400)
            if not 1 <= len(songs) <= 500: raise StudioError("Import between 1 and 500 songs.", 400)
            for song in songs: check_record(song)
            if len({s["id"] for s in songs}) != len(songs): raise StudioError("Imported song IDs must be unique.", 400)
            return {"songs": songs, "issues": {s["id"]: issues(s) for s in songs}}
        if action in ("save", "undo", "redo"):
            self.require_processing()
            async with self.studio.lock:
                self.require_processing()
                if self.studio.state in ("backing-up", "maintenance"): raise StudioError("Wait for maintenance to finish.")
                if action == 'save' and self.studio.state == 'idle':
                    for song in payload.get('songs', []):
                        if isinstance(song, dict) and (song.get('audio_quality') or {}).get('source_manifest'):
                            with contextlib.suppress(StudioError):
                                await asyncio.to_thread(self.reference.store.retain, song)
                async with self.io_lock:
                    result = await asyncio.to_thread(self.save, payload)
                    return await asyncio.to_thread(self._with_reference_audio, result, result['songs'])
        if action == "prepare":
            return await self.prepare(payload)
        async with self.studio.lock:
            check_access = await showtime_guard() if showtime_guard else None
            if action in ("start", "record-start", "stop", "jump-section", "nudge", "live-gains"):
                self.transport_revision = getattr(self, 'transport_revision', 0) + 1
            if action in ("start", "record-start"):
                self.studio._require_idle()
                prepared = showtime_prepared or self.prepared.pop(payload.get("token"), None)
                if not prepared or (showtime_prepared is None and prepared["expires"] < time.monotonic()): raise StudioError("Prepare the song again before starting.")
                if self.studio._live_candidate() or self.studio.stereo_return.active or self.studio.room_exports.routing.active:
                    raise StudioError("Use Return Live before starting Songs playback.")
                run_id = uuid4().hex
                timeline = prepared["timeline"]
                if 'marker_revision' in prepared:
                    identity = self.reference._saved_status({'song_id': prepared['song']['id']})
                    if (self.document.read()['revision'], identity['status_revision']) != prepared['marker_revision']:
                        raise EditConflict()
                    if action != 'start' or self.studio.armed:
                        raise StudioError('Disarm before auditioning section markers.', 409)
                destination = None
                if action == 'record-start':
                    if timeline['capture'] or timeline['preview']:
                        raise StudioError('Choose song playback to record from the beginning.', 400)
                    destination = await self.studio._song_recording_destination(
                        payload.get('recording'), prepared['song'], run_id, timeline['count_in'])
                    destination['song'].update(stop_at_end=timeline['stop_at_end'], record_tail_seconds=timeline['record_tail_seconds'])
                playback_metadata = {"draft": False} if showtime_prepared else self.playback_metadata(prepared["song"])
                if not self.studio.console.ip:
                    raise StudioError("Connect the XR18 in Setup before starting the click.")
                attempt = None
                try:
                    await self.studio._click_operation(self.studio.click_return.prepare)
                    recording = {}
                    if destination:
                        await self.studio._return_operation(self.studio.click_recording, self.studio.click_recording.prepare)
                        attempt = await self.studio._drive_write(self.studio.storage.begin, destination)
                        directory = await self.studio._drive_read(self.studio.storage.generation, attempt['session'], attempt['take'], attempt)
                        recording = {'recording': {'directory': str(directory), 'channels': attempt['channels'],
                                                   'reserve_bytes': self.studio.config.reserve_bytes}}
                    if check_access:
                        check_access()
                    if attempt:
                        result = await self.studio._start_capture(attempt, "song-start", run_id=run_id,
                            rate=self.studio.config.sample_rate, **timeline, **recording)
                    else:
                        result = await self.studio.engine.call("song-start", run_id=run_id,
                            rate=self.studio.config.sample_rate, **timeline)
                    if result.get("error"):
                        raise StudioError(result["error"])
                    if attempt:
                        attempt['song']['start_position'] = result.get('song_position')
                        await self.studio._drive_write(atomic_json, directory/'attempt.json', attempt)
                except Exception as error:
                    await self.studio._abort_transport(error, attempt)
                    raise
                self.session = {"run_id": run_id, "song": prepared["song"], **playback_metadata,
                                "capture": timeline["capture"], "preview": timeline['preview'] or 'marker_revision' in prepared, "warnings": prepared["warnings"]}
                self.session.update(click_enabled=timeline['click_volume'] > 0,
                                    voice_enabled=bool(timeline['clips']) and timeline['voice_volume'] > 0)
                self.session['gains'] = {key: timeline[key + '_volume'] for key in ('click', 'voice')}
                self.session.update(bypass_section_bpm=timeline['bypass_section_bpm'], stop_at_end=timeline['stop_at_end'], record_tail_seconds=timeline['record_tail_seconds'])
                self.capture = {"run_id": run_id, "boundaries": [1], "capture_key": uuid4().hex} if timeline["capture"] else None
                self.studio.engine_status = result
                self.studio.active = attempt
                self.studio.state = "recording" if attempt else "songs"
                self.studio.error = None
                return {**self.session, **({"capture_key": self.capture["capture_key"]} if self.capture else {})}
            if not self.session or payload.get("run_id") != self.session["run_id"] or self.studio.state not in ('songs', 'recording'):
                raise StudioError("This song run has ended. Refresh the playback position.")
            if action == "stop":
                await self.studio._stop()
                self.capture = None
                return {"ok": True}
            if action == "jump-section":
                if self.studio.state != 'songs' or any(self.session.get(flag) for flag in ('capture', 'preview', 'reference')):
                    raise StudioError('Section navigation requires song playback.', 409)
                sections = (self.session['song'].get('arrangement') or {}).get('sections', [])
                index = next((i for i, section in enumerate(sections) if section['id'] == payload.get('section_id')), None)
                if index is None:
                    raise StudioError('Choose a section in the playing arrangement.', 422)
                result = await self.studio.engine.call('song-jump', run_id=self.session['run_id'], section=index)
                self.studio.engine_status = result
                return result
            if action == "live-gains":
                if self.studio.state != 'songs' or any(self.session.get(flag) for flag in ('capture', 'preview', 'reference')):
                    raise StudioError('Live levels require standalone song playback.', 409)
                gains = payload.get('gains')
                if not isinstance(gains, dict) or not gains or gains.keys() - {'click', 'voice'} or any(
                    type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 1 for value in gains.values()
                ):
                    raise StudioError('Choose levels between zero and one.', 400)
                result = await self.studio.engine.call('song-gains', run_id=self.session['run_id'], **gains)
                if result.get('error'):
                    raise StudioError(result['error'], 409)
                self.session['gains'].update(gains)
                return {"gains": self.session['gains'].copy()}
            if action == "nudge":
                if self.capture: raise StudioError("Rehearsal capture uses a steady base tempo.")
                if payload.get("delta") not in (-1, 1): raise StudioError("Use a one BPM adjustment.", 400)
                return await self.studio.engine.call("song-nudge", run_id=self.session["run_id"], delta=payload["delta"])
            if action in ("mark", "undo-mark", "finish") and self.capture:
                if payload.get("capture_key") != self.capture["capture_key"]:
                    raise StudioError("Mark and finish capture from the browser that started it.")
                boundaries = self.capture["boundaries"]
                if action == "undo-mark":
                    if len(boundaries) > 1: boundaries.pop()
                else:
                    status = await self.studio.engine.call("status")
                    position = status.get("song_position", {})
                    if position.get("phase") != "song": raise StudioError("Wait until the count-in has finished.")
                    boundary = position["nearest_bar"]
                    if boundary > boundaries[-1]: boundaries.append(boundary)
                    elif action == "finish": raise StudioError("Finish after at least one complete bar in the final section.")
                result = copy.deepcopy(self.capture)
                if action == "finish":
                    await self.studio._stop()
                    result["arrangement"] = {"sections": [
                        {"id": uuid4().hex, "name": f"Section {i+1}", "bars": b-a, "bpm": None, "meter": None, "spoken_label": "", "lyrics": []}
                        for i, (a, b) in enumerate(zip(boundaries, boundaries[1:]))], "cues": []}
                    self.capture = None
                return result
            raise StudioError("Unknown Songs command.", 400)

    async def prepare(self, payload):
        prepared = await self.prepare_timeline(payload)
        token = uuid4().hex
        self.prepared = {k: v for k, v in self.prepared.items() if v["expires"] > time.monotonic()}
        if len(self.prepared) >= 8:
            self.prepared.pop(next(iter(self.prepared)))
        self.prepared[token] = {**prepared, "expires": time.monotonic()+600}
        return {"token": token, "warnings": prepared["warnings"],
                "voice_available": bool(prepared["timeline"]["clips"]), "timeline_ready": True}

    async def prepare_timeline(self, payload):
        if self.preparing:
            raise StudioError("Another song is being prepared.")
        self.preparing = True
        try:
            return await self._build_timeline(payload)
        finally:
            self.preparing = False

    async def _build_timeline(self, payload):
        song = copy.deepcopy(check_record(payload.get("song")))
        capturing = payload.get("capture") is True
        checked = {**song, "arrangement": None} if capturing else song
        invalid = issues(checked)
        if invalid: raise StudioError("Cannot start this song: " + " ".join(invalid), 400)
        options = payload.get("options", {})
        if not isinstance(options, dict): raise StudioError("Invalid playback options.", 400)
        bypass = options.get("bypass_section_bpm", False)
        if type(bypass) is not bool:
            raise StudioError("Section BPM bypass must be on or off.", 400)
        if bypass and options.get("reference"):
            raise StudioError("Turn off section BPM bypass before reference playback.", 400)
        bars = count_in(options.get("count_in", "4"))
        style = options.get('announcement_style', 'one-bar')
        if style not in ('one-bar', 'combined', 'two-bar'): raise StudioError('Choose a supported announcement style.', 400)
        style = 'one-bar'  # Legacy clients cannot restore spoken counting.
        route = options.get("route", "mono")
        if route not in ("mono", "left", "right"): raise StudioError("Choose Mono, Left only or Right only.", 400)
        volume = options.get("voice_volume", .75)
        click_volume = options.get("click_volume", .5)
        if any(type(v) not in (int, float) or not math.isfinite(v) or not 0 <= v <= 1 for v in (volume, click_volume)):
            raise StudioError("Playback volumes must be between zero and one.", 400)
        arrangement = None if capturing else song.get("arrangement")
        sections = arrangement["sections"] if arrangement else []
        stop_at_end = options.get('stop_at_end', False)
        tail_seconds = options.get('record_tail_seconds', 5)
        if type(stop_at_end) is not bool or type(tail_seconds) is not int or not 0 <= tail_seconds <= 30:
            raise StudioError('Choose auto stop and a recording tail of 0–30 whole seconds.', 400)
        if capturing or payload.get('preview') is True: stop_at_end = False
        if stop_at_end and not sections:
            raise StudioError('Add a song arrangement before enabling automatic stop.', 400)
        timeline = {"bypass_section_bpm": bypass, "sections": [{"id": s["id"], "name": s["name"], "label": s.get("spoken_label") or s["name"],
                                  "bars": s["bars"], "bpm": song["bpm"] if bypass or s.get("bpm") is None else s["bpm"],
                                  "meter": s.get("meter") or song["meter"]} for s in sections],
                    "cues": arrangement["cues"] if arrangement else [], "bpm": song["bpm"], "meter": song["meter"],
                    "pulse": song.get("pulse", "dotted"), "count_in": bars, "capture": capturing,
                    "route": route, "click_volume": click_volume if options.get("click", True) else 0,
                    "voice_volume": volume, "clips": {}, "announcement_style": style, "preview": payload.get("preview") is True,
                    "stop_at_end": stop_at_end, "record_tail_seconds": tail_seconds}
        if timeline["preview"]:
            if not timeline["sections"]: raise StudioError("Add a first section before previewing its cue.", 400)
            timeline["sections"] = [{**timeline["sections"][0], "bars": 1}]
            timeline["cues"] = []
            timeline["count_in"] = bars = 1
        warnings = []
        if (options.get("voice", True) or payload.get('prepare_muted_voice') is True) and arrangement and not capturing:
            self.require_processing()
            phrases = [s["label"] for s in timeline["sections"]] + [c["text"] for c in timeline["cues"]]
            clips, warnings = await asyncio.to_thread(self.speech.prepare, phrases, self.studio.config.sample_rate)
            timeline["clips"] = {text: c["path"] for text, c in clips.items()}
            def check_phrase(text, section):
                if text in clips and clips[text]["seconds"] > beats(section["meter"], timeline["pulse"])*60/section["bpm"]:
                    warnings.append(f"‘{text}’ is too long for its announcement bar and will be omitted. Shorten its spoken label or cue.")
            for i, section in enumerate(timeline["sections"]):
                if i or bars: check_phrase(section["label"], timeline["sections"][max(0, i-1)])
            by_id = {s["id"]: s for s in timeline["sections"]}
            for cue in timeline["cues"]: check_phrase(cue["text"], by_id[cue["section_id"]])
        if not options.get("voice", True):
            timeline['voice_volume'] = 0
        if len(json.dumps(timeline).encode()) > 1000000:
            raise StudioError("This playback timeline is too large. Shorten labels or reduce the number of custom cues.", 400)
        return {"song": song, "timeline": timeline, "warnings": warnings}
