"""Durable Pi caller for the saved hosted audio agent. No local ML or key files."""
import asyncio
import base64
import contextlib
import json
import math
from pathlib import Path
import re
import secrets
import time

import aiohttp

from .song_map import SCHEMA, research_input, to_song, validate_shape
from .storage import StudioError, atomic_json
from .song_reference import norm, retrieve, upload

PROJECT = "proj_6AaJeYo9tlpWAaFs5YvnsMal"
AGENT = "agent_6af4f84cc1148191ae8ab01792871d23"
ENVIRONMENT = "envtmpl_6af4f8be48b881918edcfb7fa084102e"
ARTIFACTS = ("song-map.json", "quality-report.json", "source-manifest.json", "report.md")
TERMINAL = {"ready", "incomplete", "failed", "cancelled", "needs_attention"}
MAX_SECONDS = 6 * 3600


def identifier(value):
    if not isinstance(value, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{8,128}", value):
        raise StudioError("Invalid analysis identifier.", 400)
    return value


def inline(path, value):
    return {"type": "inline", "path": "/workspace/inputs/" + path,
            "data": base64.b64encode(json.dumps(value, ensure_ascii=False, allow_nan=False).encode()).decode()}


async def request(key, method, path, payload=None, *, idempotency=None, binary=False):
    """Fixed provider, no redirects/proxies; never expose a response body on error."""
    if not path.startswith("/agents/") or ".." in path:
        raise StudioError("Unsupported agent operation.", 400)
    headers = {"Authorization": "Bearer " + key, "OpenAI-Beta": "agents=v1", "OpenAI-Project": PROJECT}
    if idempotency: headers["Idempotency-Key"] = idempotency
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=90), trust_env=False) as client:
            async with client.request(method, "https://api.openai.com/v1" + path, json=payload,
                                      headers=headers, allow_redirects=False) as response:
                if response.status >= 300:
                    raise StudioError(f"Hosted agent request returned HTTP {response.status}. Check project access, billing and the saved agent in OpenAI Platform.", 502)
                data = bytearray()
                async for chunk in response.content.iter_chunked(65536):
                    data.extend(chunk)
                    if len(data) > 2 * 1024 * 1024:
                        raise StudioError("Hosted agent output exceeded the download limit.", 502)
                if binary: return bytes(data)
                if response.status == 202 and method == "POST" and path.endswith("/events") and not data:
                    return {"accepted": True}
                return json.loads(data)
    except (aiohttp.ClientError, asyncio.TimeoutError, ValueError):
        raise StudioError("Connection to the hosted agent was interrupted. Resume this job; do not start a duplicate.", 503) from None


def validate_result(source, quality, manifest, baseline=None, query=None):
    """Independent mechanical checks. Model assertions are never proof of accuracy."""
    validate_shape(source, allow_legacy_lyrics=False)
    if not isinstance(quality, dict) or quality.get("status") not in ("audio_checked", "partial", "incomplete"):
        raise StudioError("The agent did not return a valid quality report.", 422)
    if not isinstance(manifest, dict): raise StudioError("Missing audio source manifest.", 422)
    if query and (norm(source["song"]["artist"]) != norm(query["artist"]) or norm(source["song"]["title"]) != norm(query["title"])):
        raise StudioError("The returned song identity differs from the requested title and artist.", 422)
    digest = quality.get("audio_sha256")
    if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
        raise StudioError("The quality report has no audio fingerprint. Audio verification is incomplete.", 422)
    manifest_digest = manifest.get("audio_sha256", manifest.get("sha256"))
    if manifest_digest != digest: raise StudioError("Audio fingerprints do not match.", 422)
    duration = source["song"]["duration_seconds"]
    if type(duration) not in (int, float) or not 0 < duration <= 1800:
        raise StudioError("The analysed recording duration is missing or unsupported.", 422)
    decoded = manifest.get("decoded_duration_seconds")
    if type(decoded) not in (int, float) or not math.isfinite(decoded) or abs(decoded - duration) > .25:
        raise StudioError("Song duration does not match the decoded reference audio.", 422)
    if not quality.get("methods") or not quality.get("validation_results"):
        raise StudioError("The agent omitted its methods or validation evidence.", 422)
    if quality.get("acceptance_thresholds", {}).get("calibrated") is not False:
        raise StudioError("The report must distinguish heuristic agreement from calibrated confidence.", 422)
    rows, chords, last_section, next_bar = [], [], 0.0, 1
    for section in source["sections"]:
        start, end = section["start_seconds"], section["end_seconds"]
        if start is None or end is None or not 0 <= start < end <= duration + .05 or start < last_section - .05:
            raise StudioError("Section times overlap or lie outside the reference audio.", 422)
        count = section["bar_count"]
        if type(count) is not int or count < 1 or section["start_bar"] != next_bar or section["end_bar"] != next_bar + count - 1:
            raise StudioError("Section bar ranges are inconsistent.", 422)
        last_section, next_bar = end, next_bar + count
        # Vocal pickups can belong to the following section while starting in
        # the preceding bar. Match the playback renderer's global coordinates.
        pickup_start = max(0.0, start - (end - start) / count)
        for kind, entries in (("lyrics", section["lyrics"]), ("chords", section["chords"])):
            previous = -1.0
            for entry in entries:
                onset = entry["start_seconds"]
                if onset is not None:
                    if not 0 <= onset <= duration or onset < previous or not pickup_start <= onset <= end + .05:
                        raise StudioError("A lyric/chord onset is unordered or outside its section.", 422)
                    previous = onset
                if kind == "lyrics":
                    rows.append(entry)
                    finish = entry["end_seconds"]
                    if finish is not None and (onset is None or not onset < finish <= duration):
                        raise StudioError("A lyric has an invalid ending.", 422)
                    bar, beat = entry["start_bar"], entry["start_beat"]
                    if bar is not None and not max(1, section["start_bar"] - 1) <= bar <= section["end_bar"]:
                        raise StudioError("A lyric playback bar lies outside its section.", 422)
                else:
                    chords.append(entry)
                    bar, beat = entry["bar"], entry["beat"]
                    if bar is not None and not 1 <= bar <= count:
                        raise StudioError("A chord playback bar lies outside its section.", 422)
                if (bar is None) != (beat is None) or (beat is not None and beat < 1):
                    raise StudioError("Incomplete playback coordinates in the agent result.", 422)
                if bar is not None and onset is not None:
                    meter = source["song"]["time_signature"]
                    for change in source["timing_changes"]:
                        if change["start_bar"] is not None and change["start_bar"] <= section["start_bar"] and change["time_signature"]:
                            meter = change["time_signature"]
                    if meter:
                        from .songs import beats
                        try: per_bar = beats(meter)
                        except (ValueError, ZeroDivisionError): raise StudioError("Invalid source meter.", 422) from None
                        local_bar = bar - section["start_bar"] + 1 if kind == "lyrics" else bar
                        playback = start + ((local_bar - 1) * per_bar + beat - 1) / (count * per_bar) * (end - start)
                        if beat >= per_bar + 1 or abs(playback - onset) > .5:
                            raise StudioError("Playback bar/beat coordinates conflict with updated audio timings. Nothing was imported.", 422)
    if baseline:
        old_rows = [x for s in baseline["sections"] for x in s["lyrics"]]
        old = [x["text"].strip() for x in old_rows if x["text"] and x["text"].strip()]
        new = [(x["text"] or "").strip() for x in rows]
        # Require ordered preservation, including repeated lines, while allowing sourced additions.
        cursor = iter(new)
        if len(rows) < len(old_rows) or any(not any(candidate == line for candidate in cursor) for line in old):
            raise StudioError("The analysis omitted, reordered or altered an existing lyric row.", 422)
        if len(chords) < sum(len(s["chords"]) for s in baseline["sections"]):
            raise StudioError("The analysis dropped supplied chord events. Retain uncertain events for review.", 422)
    for name, entries in (("lyric_measurements", rows), ("chord_measurements", chords)):
        measurements = quality.get(name)
        if not isinstance(measurements, list) or len(measurements) != len(entries):
            raise StudioError("The report must account for every lyric and chord event.", 422)
        for index, measurement in enumerate(measurements):
            if not isinstance(measurement, dict) or measurement.get("index") != index or measurement.get("status") not in ("corroborated", "estimated", "needs_review", "unmeasured") or not measurement.get("evidence"):
                raise StudioError("A timing item is missing its evidence or uncertainty label.", 422)
    # All-verified is deliberately not accepted as a blanket playback guarantee.
    song = to_song(source, allow_legacy_lyrics=False)
    song["verification_notes"].append("Hosted audio analysis: " + quality["status"] + ". Model agreement is not calibrated confidence; consult the per-item quality report.")
    return song, {"status": quality["status"], "text_rows": len(rows), "chord_events": len(chords),
                  "all_timings_verified": False, "unresolved": quality.get("unresolved", [])}


class SongAgentJobs:
    def __init__(self, root):
        self.root = Path(root) / "song-agent-jobs"
        self.tasks = {}
        self.lock = asyncio.Lock()

    def folder(self, job_id):
        return self.root / identifier(job_id)

    def load(self, job_id):
        try: return json.loads((self.folder(job_id) / "job.json").read_text(encoding="utf-8"))
        except (OSError, ValueError): raise StudioError("Analysis job not found.", 404) from None

    def save(self, job):
        folder = self.folder(job["id"])
        folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        job["updated_at"] = time.time()
        atomic_json(folder / "job.json", job)

    def status(self, job_id):
        job = self.load(job_id)
        public = {k: v for k, v in job.items() if k not in ("input", "message", "message_key")}
        if job["status"] not in TERMINAL and job_id not in self.tasks:
            public["status"] = "resume_required"
            public["message"] = job.get("message", "") + " Resume the existing hosted session after unlocking Song lookup."
        else: public["message"] = job.get("message", "")
        if job["status"] == "ready":
            public["song"] = json.loads((self.folder(job_id) / "draft.json").read_text(encoding="utf-8"))
        return public

    async def start(self, key, payload):
        query = research_input(payload)
        baseline = payload.get("source_map")
        if baseline is not None: validate_shape(baseline, allow_legacy_lyrics=False)
        async with self.lock:
            if self.tasks: raise StudioError("An audio analysis is already running on this Pi.", 409)
            # Client-generated identity makes retries after a dropped HTTP response safe.
            job_id = identifier(payload.get("job_id"))
            if (self.folder(job_id) / "job.json").exists(): return self.status(job_id)
            if self.root.exists():
                for path in self.root.glob("*/job.json"):
                    prior = json.loads(path.read_text(encoding="utf-8"))
                    if prior["status"] not in TERMINAL:
                        raise StudioError("An unfinished hosted analysis exists. Resume it before starting another.", 409)
            job = {"id": job_id, "status": "starting", "created_at": time.time(), "session_id": None,
                   "message_key": secrets.token_hex(24), "submitted": False,
                   "input": {**query, "source_map": baseline}, "agent_id": AGENT, "project_id": PROJECT,
                   "message": "Creating hosted analysis environment."}
            self.save(job)
            self.launch(key, job)
            return self.status(job_id)

    def launch(self, key, job):
        task = asyncio.create_task(self.run(key, job))
        self.tasks[job["id"]] = task
        task.add_done_callback(lambda completed: self.tasks.pop(job["id"], None))

    async def resume(self, key, job_id):
        async with self.lock:
            if job_id in self.tasks: return self.status(job_id)
            if self.tasks: raise StudioError("Another analysis is running.", 409)
            job = self.load(job_id)
            if job["status"] in TERMINAL: return self.status(job_id)
            if not job.get("session_id"):
                raise StudioError("Session creation was interrupted. Check OpenAI Platform before starting a replacement; it was not retried.", 409)
            self.launch(key, job)
            return self.status(job_id)

    async def cancel(self, key, job_id):
        job = self.load(job_id)
        if job["status"] in TERMINAL: return self.status(job_id)
        if job.get("session_id"):
            await request(key, "POST", "/agents/sessions/" + identifier(job["session_id"]) + "/events",
                          {"events": [{"type": "agent.session.input.cancel"}]}, idempotency="cancel-" + job_id)
        task = self.tasks.get(job_id)
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError): await task
        job.update(status="cancelled", message="Analysis cancellation sent. Completed work remains in OpenAI Platform.")
        self.save(job)
        return self.status(job_id)

    async def run(self, key, job):
        try:
            if not job.get("session_id"):
                files = [inline("request.json", job["input"]), inline("song-map.schema.json", SCHEMA)]
                created = await request(key, "POST", "/agents/sessions", {
                    "agent_id": AGENT, "environment": {"type": "openai_hosted", "container_size": "large",
                    "environment_template_id": ENVIRONMENT, "files": files}})
                job["session_id"] = identifier(created["id"])
                self.save(job)  # Persist before any billable model turn is submitted.
            base = "/agents/sessions/" + identifier(job["session_id"])
            if not job["submitted"]:
                await self.wait_ready(key, job, base)
                message = ("Complete the song research and audio QC job in /workspace/inputs/request.json. "
                    "Use /workspace/inputs/song-map.schema.json exactly for song-map.json. "
                    "Use /workspace/audio-env/bin/python for audio packages. Retrieve official audio automatically. "
                    "In source-manifest.json include top-level audio_sha256 and decoded_duration_seconds. "
                    "In quality-report.json include validation_results and unresolved. "
                    "Include ordered lyric_measurements and chord_measurements arrays, one record per output item, "
                    "with zero-based index, status (corroborated/estimated/needs_review/unmeasured), and nonempty evidence. "
                    "Playback bar/beat must agree with section-interpolated seconds within 0.5 seconds; otherwise use null coordinates. "
                    "Keep every supplied lyric row in order, including repeats. Do not omit uncertain lines. "
                    "Export the four required artifacts under /workspace/outputs. "
                    "If hosted audio retrieval fails, write /workspace/outputs/reference-request.json with url "
                    "(https://www.youtube.com/watch?v=VIDEO_ID), title (exact provider track title, including edition), "
                    "artist, album, channel_id. Resolve this official digital album identity from evidence. "
                    "Finish the turn so the Pi can automatically fetch and attach the audio, then continue in the next turn.")
                await request(key, "POST", base + "/events", {"events": [{"type": "agent.session.input.message",
                    "input": [{"role": "user", "content": [{"type": "input_text", "text": message}]}]}]},
                    idempotency=job["message_key"])
                job["submitted"] = True
                self.save(job)
            failures = 0
            while time.time() - job["created_at"] < MAX_SECONDS:
                try:
                    session = await request(key, "GET", base)
                    turns = await request(key, "GET", base + "/turns?order=desc&limit=100")
                    failures = 0
                except StudioError:
                    failures += 1
                    if failures >= 5: raise
                    await asyncio.sleep(min(60, failures * 10))
                    continue
                job["usage"] = session.get("usage")
                roots = [t for t in turns.get("data", []) if not t.get("subagent_id")]
                latest = roots[0] if roots else None
                if session.get("status") in ("failed", "requires_action") or (latest and latest.get("status") in ("failed", "cancelled")):
                    job.update(status="needs_attention", message="The hosted session stopped or needs input. Inspect its run in OpenAI Platform; no permissions were automatically granted.")
                    self.save(job)
                    return
                if latest and latest.get("status") == "completed" and session.get("status") == "idle":
                    if latest["id"] != job.get("continued_turn_id"):
                        if not await self.collect(key, job, identifier(latest["id"]), session): return
                job.update(status="running", message="Hosted agent is researching and analysing the recording. Closing this dialog does not stop the job.")
                self.save(job)
                await asyncio.sleep(15)
            await request(key, "POST", base + "/events", {"events": [{"type": "agent.session.input.cancel"}]}, idempotency="timeout-" + job["id"])
            job.update(status="needs_attention", message="The six-hour job limit was reached; cancellation was sent. Inspect the hosted run.")
            self.save(job)
        except asyncio.CancelledError:
            raise  # App restart keeps the cloud session and durable checkpoint for resume.
        except StudioError as error:
            job.update(status="interrupted", message=str(error))
            self.save(job)
        except Exception:
            job.update(status="interrupted", message="The analysis monitor stopped. Resume the saved job; inspect the hosted session if it cannot resume.")
            self.save(job)
        finally:
            key = None

    async def wait_ready(self, key, job, base):
        session = await request(key, "GET", base)
        environment = identifier(session["environment"]["id"])
        job["environment_id"] = environment
        for _ in range(90):
            state = await request(key, "GET", "/agents/environments/" + environment)
            status = state.get("status")
            if status in ("ready", "connected"): return
            if status in ("expired", "failed", "suspended", "disconnected"):
                raise StudioError("Hosted audio environment is " + status + ". Inspect the saved session before resuming.", 502)
            job.update(status="preparing", message="Preparing the hosted audio environment. Analysis starts only when its tools are ready.")
            self.save(job)
            await asyncio.sleep(10)
        raise StudioError("Hosted environment startup exceeded 15 minutes. Resume this session after checking its status.", 503)

    async def collect(self, key, job, turn_id, session):
        base = "/agents/sessions/" + identifier(job["session_id"])
        found, after = {}, ""
        for _ in range(20):
            listing = await request(key, "GET", base + "/artifacts?order=desc&limit=100" + after)
            for entry in listing.get("data", []):
                name = entry.get("path", "").removeprefix("/workspace/outputs/")
                if entry.get("turn_id") == turn_id and name in (*ARTIFACTS, "reference-request.json"):
                    found[name] = entry
            if not listing.get("has_more"): break
            after = "&after=" + identifier(listing["last_id"])
        folder = self.folder(job["id"])
        for name, entry in found.items():
            if entry.get("size_bytes", 0) > 2 * 1024 * 1024:
                raise StudioError("A hosted report is too large to import.", 422)
            data = await request(key, "GET", base + "/artifacts/" + identifier(entry["id"]) + "/content", binary=True)
            (folder / name).write_bytes(data)
        job["turn_id"] = turn_id
        job["artifacts"] = list(found)
        if not set(ARTIFACTS).issubset(found) and "reference-request.json" in found:
            if job.get("reference_turn_id") not in (None, turn_id):
                job.update(status="incomplete", message="The agent requested another reference after the bounded automatic upload. Inspect the hosted report.")
                self.save(job)
                return False
            job.update(status="fetching_audio", message="Pi is retrieving the official reference for the hosted analysis.", reference_turn_id=turn_id)
            self.save(job)
            spec = json.loads((folder / "reference-request.json").read_text(encoding="utf-8"))
            audio, manifest = await retrieve(spec, folder)
            if not job.get("audio_file_id"):
                job["audio_file_id"] = identifier(await upload(key, PROJECT, audio))
                self.save(job)
            environment = identifier(session["environment"]["id"])
            await request(key, "POST", "/agents/environments/" + environment + "/files",
                          {"type": "file_id", "file_id": job["audio_file_id"], "path": "/workspace/inputs/reference.webm"})
            await request(key, "POST", "/agents/environments/" + environment + "/files", inline("reference-manifest.json", manifest))
            message = ("The Pi automatically retrieved and uploaded the official reference: /workspace/inputs/reference.webm "
                       "and /workspace/inputs/reference-manifest.json. Verify the SHA-256 and decoded duration against this manifest. "
                       "Continue the original analysis and export all four required outputs. Preserve per-item evidence and uncertainty. "
                       "Remove the fulfilled reference-request.json from outputs before completing.")
            await self.continue_turn(key, job, turn_id, message, "audio")
            return True
        if not set(ARTIFACTS).issubset(found):
            job.update(status="incomplete", message="The hosted run finished without all required audio-QC artifacts. Inspect its report in OpenAI Platform.")
            self.save(job)
            return False
        try:
            source, quality, manifest = [json.loads((folder / name).read_text(encoding="utf-8")) for name in ARTIFACTS[:3]]
            song, assessment = validate_result(source, quality, manifest, job["input"].get("source_map"), job["input"])
            if job.get("audio_file_id"):
                uploaded = json.loads((folder / "reference-manifest.json").read_text(encoding="utf-8"))
                if quality["audio_sha256"] != uploaded["audio_sha256"]:
                    raise StudioError("The report analysed different bytes from the Pi's reference upload.", 422)
            atomic_json(folder / "draft.json", song)
            job.update(status="ready", message="Audio analysis draft ready for review. Uncertain timings remain labelled.", assessment=assessment)
        except (StudioError, ValueError, TypeError, KeyError) as error:
            problem = str(error) if isinstance(error, StudioError) else "The hosted artifacts failed format validation. Nothing was imported."
            retries = job.get("correction_turns", [])
            if turn_id not in retries and len(retries) < 2:
                message = ("The Pi's independent validator rejected the artifacts: " + problem +
                           " Correct the specific failure while preserving all lyric rows and genuine uncertainty. "
                           "Do not invent evidence or weaken thresholds. Re-export all four outputs. "
                           "If the failure cannot be fixed from the available evidence, export an honest incomplete report.")
                await self.continue_turn(key, job, turn_id, message, "correction")
                return True
            job.update(status="incomplete", message=problem)
        self.save(job)
        return False

    async def continue_turn(self, key, job, turn_id, message, kind):
        await request(key, "POST", "/agents/sessions/" + identifier(job["session_id"]) + "/events",
                      {"events": [{"type": "agent.session.input.message", "input": [{"role": "user",
                      "content": [{"type": "input_text", "text": message}]}]}]}, idempotency=kind + "-" + turn_id)
        job["continued_turn_id"] = turn_id
        if kind == "correction": job.setdefault("correction_turns", []).append(turn_id)
        self.save(job)

    async def close(self):
        tasks = list(self.tasks.values())
        for task in tasks: task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
