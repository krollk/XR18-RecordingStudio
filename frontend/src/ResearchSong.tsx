import { useToastNotice } from "./Feedback";
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { NavLink } from 'react-router-dom';
import { Download, Search } from 'lucide-react';
import { Modal } from './Modal';
import { integration, uploadResearchAudio } from './openai-client';
import { useResearchConnection } from './useResearchConnection';
import type { Song } from './song-types';
import type { ReferenceInfo } from './useReferencePlayback';
type Routine={ label:string; status:string; detail:string };
type Job = { id:string; status:string; message:string; song?:Song; started_at?:string; created_at?:string; timeout_seconds?:number;
  activity?:{time:string;elapsed_seconds:number;message:string}[];
  query?:{ title:string; artist:string; recording:string; audio_reference_url?:string; upload_id?:string; allow_cloud_audio?:boolean };
  results:{ usage_priced_usd?:number }[];
  quality?:{ issues:string[]; all_timings_verified:boolean; playback_valid?:boolean; routines?:Record<string,Routine>;
    published_chart?:{status:string;limitation:string;sections:{section_id:string;name:string;source_url:string;location:string;match:string;chords:{chord:string}[]}[]};
    chord_analysis?:{time_domain_events?:number};
    research?:{missing:string[];text_rows:number;timed_lyric_rows:number;unplaced_lyric_rows?:number;sections:number;total_bars?:number|null;chord_events:number;bpm:number|null;key:string|null} } };
const storage = 'xr18-song-research-job';
export function lastResearchActivity() {
  try { return localStorage.getItem(storage); } catch { return null; }
}
export type ResearchEntry = {kind:'new'} | {kind:'song'; song:Song; reference:ReferenceInfo|null} | {kind:'activity'; jobId:string};

function currentChart(song:Song, reference:ReferenceInfo|null) {
  const { id, title, artist, recording, bpm, key, meter, pulse, duration_seconds, first_downbeat_seconds,
    arrangement, unplaced_lyrics, sources, verification_notes, unresolved_structure, unresolved_timing_changes } = song;
  return { id, title, artist, recording, bpm, key, meter, pulse, duration_seconds, first_downbeat_seconds,
    arrangement, unplaced_lyrics, sources, verification_notes, unresolved_structure, unresolved_timing_changes,
    reference_timing: reference?.audio_sha256 ? {
      audio_sha256: reference.audio_sha256, timing: reference.timing, alignment: reference.alignment,
      saved_alignment: reference.saved_alignment, edited_grid: reference.review?.edited_grid,
      section_downbeats: reference.anchors.filter(a => a.bar === 1 && a.beat === 1),
      unmapped_ranges: reference.review?.unmapped_ranges,
    } : undefined };
}
const referenceKey=(value:string)=>{
  try { const u=new URL(value.trim());return u.hostname==='youtu.be'?u.pathname.slice(1):u.searchParams.get('v')||value.trim(); }
  catch { return value.trim(); }
};
export function ResearchSong({ entry, onClose, onResult }:{ entry:ResearchEntry; onClose:()=>void; onResult:(song:Song)=>void }) {
  const initial = entry.kind === 'song' ? entry.song : null;
  const [title, setTitle] = useState(initial?.title === 'Untitled song' ? '' : initial?.title || '');
  const [artist, setArtist] = useState(initial?.artist || '');
  const [recording, setRecording] = useState(initial?.recording || '');
  const [reason, setReason] = useState('');
  const [audioReferenceUrl,setAudioReferenceUrl] = useState('');
  const [audioFile,setAudioFile] = useState<File|null>(null);
  const [uploaded,setUploaded] = useState('');
  const [allowCloud,setAllowCloud] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const [job, setJob] = useState<Job|null>(null);
  const [previousId, setPreviousId] = useState('');
  const [loaded, setLoaded] = useState(entry.kind === 'new');
  const [attempt, setAttempt] = useState(0);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  useToastNotice(error, "error");
  const [now,setNow] = useState(Date.now());
  const [downloading,setDownloading] = useState(false);
  const request = useRef<{input:string; id:string} | null>(null);
  const connection = useResearchConnection();
  const running = submitting || job?.status === 'running';
  useEffect(() => {
    if (!running) return;
    const timer=window.setInterval(()=>setNow(Date.now()),1000);
    return ()=>window.clearInterval(timer);
  },[running]);
  useEffect(() => {
    let active = true;
    async function loadHistory() {
      if (entry.kind === 'new') return;
      try {
        const result = entry.kind === 'song'
          ? await integration<Job|null>('research-history', {song_id:entry.song.id})
          : await integration<Job>('cloud-status', {job_id:entry.jobId});
        if (!active) return;
        if (result?.query) {
          const q = result.query;
          if (entry.kind === 'activity') {
            setTitle(q.title); setArtist(q.artist); setRecording(q.recording);
          }
          setAudioReferenceUrl(q.audio_reference_url || '');
          setUploaded(q.upload_id || ''); setAllowCloud(Boolean(q.allow_cloud_audio));
        }
        setPreviousId(result?.id || '');
        if (entry.kind === 'activity' || result?.status === 'running') setJob(result);
        setLoaded(true);
      } catch (failure) {
        if (active) setError(failure instanceof Error ? failure.message : 'Research history unavailable.');
      }
    }
    void loadHistory();
    return () => { active = false; };
  }, [entry, attempt]);
  const runningJob = job?.status === 'running' ? job.id : null;
  useEffect(() => {
    if (!runningJob) return;
    let active = true;
    let timer:number;
    async function poll() {
      try {
        const result = await integration<Job>('cloud-status', {job_id:runningJob});
        if (!active) return;
        setJob(result);
        if (result.status === 'running') timer = window.setTimeout(poll, 3000);
      } catch (failure) {
        if (!active) return;
        setError(failure instanceof Error ? failure.message : 'Progress unavailable.');
        timer = window.setTimeout(poll, 5000);
      }
    }
    timer = window.setTimeout(poll, 1000);
    return () => { active = false; window.clearTimeout(timer); };
  }, [runningJob]);
  async function downloadLog() {
    if (!job) return;
    setDownloading(true);setError('');
    try {
      const log=await integration<unknown>('research-log',{job_id:job.id});
      const url=URL.createObjectURL(new Blob([JSON.stringify(log,null,2)],{type:'application/json'}));
      const link=document.createElement('a');link.href=url;link.download=`song-research-${job.id}.json`;link.click();
      window.setTimeout(()=>URL.revokeObjectURL(url),1000);
    } catch (failure) { setError(failure instanceof Error ? failure.message : 'Log download failed.'); }
    finally { setDownloading(false); }
  }
  const elapsed=job ? running ? Math.max(0,Math.floor((now-Date.parse(job.started_at || job.created_at || ''))/1000)) :
    Math.floor(job.activity?.at(-1)?.elapsed_seconds || 0) : 0;
  const clock=(seconds:number)=>`${Math.floor(seconds/60)}:${String(Math.floor(seconds%60)).padStart(2,'0')}`;
  const completeness=job?.quality?.research;
  const chordReview = (job?.song?.arrangement?.sections || []).map(section => ({
    section,
    candidates: (section.chords || []).filter(chord => chord.timing_review?.status === 'unresolved' &&
      chord.bar != null && chord.beat != null),
  })).filter(group => group.candidates.length);
  const usingFile = Boolean(audioFile || uploaded);
  const canStart = usingFile ? (!allowCloud || connection.keyReady) : audioReferenceUrl.trim() ? connection.keyReady : connection.available;
  const recordingLabel = usingFile ? 'Supplied audio file' : audioReferenceUrl.trim() ? 'Supplied audio reference' : 'Original album release';
  const sameQuery=job?.query?.title.toLowerCase()===title.trim().toLowerCase() && job.query.artist.toLowerCase()===artist.trim().toLowerCase()
    && referenceKey(job.query.audio_reference_url||'')===referenceKey(audioReferenceUrl)
    && job.query.recording===(recording.trim() || recordingLabel)
    && (job.query.upload_id || '')===uploaded && (!usingFile || Boolean(uploaded) && Boolean(job.query.allow_cloud_audio)===allowCloud);
  const activity = entry.kind === 'activity';
  const canResume = Boolean(activity && job && sameQuery && ['incomplete','interrupted','failed'].includes(job.status));
  const lockedInputs = running || !loaded || activity;
  const canSubmit = loaded && !running && canStart && (!initial || !!reason.trim()) && (!activity || canResume);
  const sections = initial?.arrangement?.sections || [];
  const lyrics = sections.flatMap(s => s.lyrics).concat(initial?.unplaced_lyrics || []);
  async function start(event:FormEvent) {
    event.preventDefault();
    if (!canSubmit) return;
    setSubmitting(true); setError('');
    try {
      const uploadId = audioFile && (!uploaded || (!initial && !request.current))
        ? (await uploadResearchAudio(audioFile)).upload_id : uploaded;
      if (uploadId) setUploaded(uploadId);
      const input = { title, artist, recording, audio_reference_url:audioReferenceUrl,
        ...(entry.kind === 'song' ? {song_id:entry.song.id, current_song:currentChart(entry.song, entry.reference), review_reason:reason.trim(),
          previous_job_id:previousId || null} : {}),
        ...(uploadId ? {upload_id:uploadId,allow_cloud_audio:allowCloud} : {}) };
      const signature = JSON.stringify(input);
      if (request.current?.input !== signature) request.current = {input:signature, id:crypto.randomUUID()};
      const result = await integration<Job>('research-start', canResume && job?.query
        ? { ...job.query, job_id:job.id, resume:true }
        : { ...input, job_id:request.current.id });
      request.current = null;
      try { localStorage.setItem(storage, result.id); } catch { /* Progress remains open in this dialog. */ }
      setPreviousId(result.id);
      setJob(result);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Research could not start.');
    }
    finally { setSubmitting(false); }
  }
  return <Modal title="Research song" onClose={onClose}>
    <p>Find the song’s structure, key, tempo, chords and lyrics. Studio builds a bar map when the recording supports it and shows the checks that still need review.</p>
    <form className="song-research-form" onSubmit={start}>
      {!loaded && (error ? <button type="button" onClick={() => {setError(''); setAttempt(n => n + 1);}}>Retry loading research history</button>
        : <p role="status">Loading research history…</p>)}
      {initial && <>
        <details><summary>Current song · {sections.length} sections · {lyrics.length} lyric lines</summary>
          <p>{[initial.bpm && `${initial.bpm} BPM`, initial.key, initial.meter].filter(Boolean).join(' · ')}</p>
          <ul>{sections.map(s => <li key={s.id}>{s.name} · {s.bars ?? 'Unresolved'} bars · {s.lyrics.length} lyric lines · {s.chords?.length || 0} chords</li>)}</ul>
          <p>Includes the current lyrics, chord positions, timings and cues, including unsaved edits.</p>
        </details>
        {loaded && <p className="hint">{previousId ? 'This review includes the last research log for this song.' : 'This song has no previous research log.'}</p>}
        <label>What should Studio review?<textarea required maxLength={2000} value={reason} disabled={running}
          placeholder="For example, check the first chorus against the recording. I moved its first lyric."
          onChange={e => setReason(e.target.value)}/></label>
      </>}
      <label>Song title<input required maxLength={240} value={title} disabled={lockedInputs} onChange={e=>{setTitle(e.target.value);}} /></label>
      <label>Artist<input required maxLength={240} value={artist} disabled={lockedInputs} onChange={e=>{setArtist(e.target.value);}} /></label>
      <label>Version (optional)<input maxLength={240} value={recording} disabled={lockedInputs} placeholder={recordingLabel} onChange={e=>{setRecording(e.target.value);}} />
        <span className="hint">Without a reference URL or version, use the original album recording.</span></label>
      <label>Audio reference URL (optional)<input type="url" maxLength={2048} value={audioReferenceUrl} disabled={lockedInputs || usingFile} placeholder="https://music.youtube.com/watch?v=…" onChange={e=>{setAudioReferenceUrl(e.target.value);}} />
        <span className="hint">Use a public YouTube or YouTube Music link. Its full recording takes priority, including video edits or live versions. If unavailable, research stops without substituting another recording.</span></label>
      <label>Use an audio file<input ref={fileInput} type="file" accept=".wav,.flac,.mp3,.m4a" disabled={lockedInputs || Boolean(audioReferenceUrl.trim())}
        onChange={e=>{setAudioFile(e.target.files?.[0] || null);setUploaded('');setAllowCloud(false);}}/>
        <span className="hint">WAV, FLAC, MP3 or M4A. Up to 128 MiB and 15 minutes.</span></label>
      {usingFile && <><label><input type="checkbox" checked={allowCloud} disabled={lockedInputs}
        onChange={e=>setAllowCloud(e.target.checked)}/> Allow OpenAI, Replicate and ElevenLabs to receive audio for cloud analysis</label>
        <p className="hint">Pi-only analysis can check harmony. Bar and lyric timing may remain unresolved.</p>
        <button type="button" disabled={lockedInputs} onClick={()=>{setAudioFile(null);setUploaded('');setAllowCloud(false);if(fileInput.current) fileInput.current.value='';}}>Clear audio file</button></>}
      {!connection.available && (!usingFile || allowCloud) && <p role="status">{connection.message}{' '}<NavLink to="/setup?section=openai" onClick={onClose}>Open Song lookup settings</NavLink></p>}
      {Boolean(connection.unavailable_providers?.length) && <p role="status">{connection.message}</p>}
      {job && <section className="research-progress" aria-label="Research progress">
        {job.query && <p><strong>{job.query.title}</strong> · {job.query.artist}</p>}
        {job.query?.audio_reference_url && <p className="hint">Selected audio: <a href={job.query.audio_reference_url} target="_blank" rel="noreferrer">Your supplied reference</a></p>}
        <p role="status"><strong>{job.status === 'incomplete' ? 'Partial result · ' : ''}</strong>{job.message}</p>
        {(running || elapsed>0) && <p className="hint">Elapsed {clock(Number.isFinite(elapsed)?elapsed:0)}{job.timeout_seconds ? ` · Up to ${clock(job.timeout_seconds)} per attempt` : ''}</p>}
        {running && <p className="hint">After the upload or request finishes, research continues on the Pi even if you close this window.</p>}
        {completeness && <dl className="research-summary">
          <div><dt>Tempo</dt><dd>{completeness.bpm ? `${completeness.bpm} BPM` : 'Missing'}</dd></div>
          <div><dt>Key</dt><dd>{completeness.key || 'Missing'}</dd></div>
          <div><dt>Structure</dt><dd>{completeness.sections ? `${completeness.sections} sections` : 'Missing'}</dd></div>
          <div><dt>Bars</dt><dd>{completeness.total_bars ?? 'Missing'}</dd></div>
          <div><dt>Lyrics</dt><dd>{completeness.text_rows} lines{completeness.unplaced_lyric_rows ? ` · ${completeness.unplaced_lyric_rows} unplaced` : ''}</dd></div>
          <div><dt>Chords</dt><dd>{completeness.chord_events} placed{job.quality?.chord_analysis?.time_domain_events ? ` · ${job.quality.chord_analysis.time_domain_events} audio intervals` : ''}</dd></div>
        </dl>}
        {job.quality?.routines && <details open><summary>{job.quality.playback_valid ? 'Playable draft' : 'Detection results'}</summary>
          <dl className="research-summary">{Object.entries(job.quality.routines).map(([key,routine])=><div key={key}>
            <dt>{routine.label}</dt><dd>{routine.detail}</dd>
          </div>)}</dl>
          {job.song?.arrangement?.sections.some(section=>section.bars !== null) && <ul>
            {job.song.arrangement.sections.map(section=><li key={section.id}>{section.name} · {section.bars ?? 'Unresolved'}{section.bars === null ? '' : ' bars'}</li>)}
          </ul>}
        </details>}
        {job.quality?.published_chart?.sections.length ? <details open><summary>Published chord candidates</summary>
          <p className="hint">Chart evidence; confirm the recording and timing before using it for playback.</p>
          <ul>{job.quality.published_chart.sections.map(section=><li key={section.section_id}>
            <strong>{section.name}</strong>: {section.chords.map(event=>event.chord).join(' – ') || 'Measure counts only'} · <a href={section.source_url} target="_blank" rel="noreferrer">Chart source</a> ({section.location})
          </li>)}</ul>
          <p className="hint">{job.quality.published_chart.limitation}</p>
        </details> : null}
        {!!chordReview.length && <details className="research-activity">
          <summary>Chords to review ({chordReview.reduce((n, group) => n + group.candidates.length, 0)})</summary>
          {chordReview.map(({section, candidates}) => <div key={section.id}>
            <strong>{section.name}</strong>
            <ul>{candidates.map((chord, i) => <li key={i}>
              Bar {chord.bar} · beat {Number(chord.beat!.toFixed(2))} · {chord.chord}
            </li>)}</ul>
          </div>)}
        </details>}
        <details open className="research-activity"><summary>Activity log</summary>
          <ol role="log" aria-label="Research activity" aria-live="polite">
            {(job.activity?.length ? job.activity : [{time:job.created_at || '',elapsed_seconds:0,message:job.message}]).map((event,i)=><li key={i}>
              <time title={event.time}>{clock(event.elapsed_seconds)}</time><span>{event.message}</span>
            </li>)}
          </ol>
          <button type="button" disabled={downloading} onClick={()=>void downloadLog()}><Download size={16}/>{downloading?'Preparing log…':'Download full log'}</button>
          <p className="hint">Includes prompts, responses, source checks and usage. Credentials are removed.</p>
        </details>
        {job.quality?.issues?.map((issue,i)=><p className="notice" key={i}>{issue}</p>)}
        {job.status !== 'running' && <p className="hint">API usage estimate: ${job.results.reduce((sum,r)=>sum+(r.usage_priced_usd||0),0).toFixed(3)}. Provider billing may differ.</p>}
      </section>}
      {(!usingFile || allowCloud) && <p className="hint">Provider charges can apply.</p>}
      <div className="dialog-actions"><button type="button" onClick={onClose}>Close</button>
        {job?.song && sameQuery && !running && <button type="button" onClick={()=>onResult(job.song!)}>{job.status==='incomplete'?'Review partial draft':'Review researched song'}</button>}
        {(!activity || canResume || running) && <button className="primary" disabled={!canSubmit}><Search size={16}/>{running ? 'Researching…' : canResume ? 'Resume research' : initial ? 'Start review' : job ? 'Run new research' : 'Research song'}</button>}
      </div>
    </form>
  </Modal>;
}
