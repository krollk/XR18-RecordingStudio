import { useToastNotice } from "./Feedback";
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { NavLink } from 'react-router-dom';
import { Download, Search } from 'lucide-react';
import { Modal } from './Modal';
import { integration } from './openai-client';
import { useResearchConnection } from './useResearchConnection';
import type { Song } from './song-types';
type Job = { id:string; status:string; message:string; song?:Song; started_at?:string; created_at?:string; timeout_seconds?:number;
  activity?:{time:string;elapsed_seconds:number;message:string}[];
  query?:{ title:string; artist:string; recording:string; audio_reference_url?:string };
  results:{ usage_priced_usd?:number }[];
  shared_budget?:{limit_usd:number;remaining_guard_usd:number};
  quality?:{ issues:string[]; all_timings_verified:boolean; research?:{missing:string[];text_rows:number;timed_lyric_rows:number;unplaced_lyric_rows?:number;sections:number;total_bars?:number|null;chord_events:number;bpm:number|null;key:string|null} } };
const storage = 'xr18-song-research-job';
const referenceKey=(value:string)=>{
  try { const u=new URL(value.trim());return u.hostname==='youtu.be'?u.pathname.slice(1):u.searchParams.get('v')||value.trim(); }
  catch { return value.trim(); }
};
export function ResearchSong({ initial, onClose, onResult }:{ initial:Song|null; onClose:()=>void; onResult:(song:Song)=>void }) {
  const [title, setTitle] = useState(() => {
    const source = initial?.source_map;
    if (source && typeof source === 'object' && 'song' in source) {
      const metadata = source.song;
      if (metadata && typeof metadata === 'object' && 'title' in metadata && typeof metadata.title === 'string') return metadata.title;
    }
    return initial?.title === 'Untitled song' ? '' : initial?.title || '';
  });
  const [artist, setArtist] = useState(initial?.artist || '');
  const [recording, setRecording] = useState('');
  const [audioReferenceUrl,setAudioReferenceUrl] = useState('');
  const [jobId, setJobId] = useState(() => localStorage.getItem(storage) || '');
  const [job, setJob] = useState<Job|null>(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  useToastNotice(error, "error");
  const [now,setNow] = useState(Date.now());
  const [downloading,setDownloading] = useState(false);
  const queryEdited=useRef(false);
  const connection = useResearchConnection();
  const running = submitting || job?.status === 'running';
  useEffect(() => {
    if (!running) return;
    const timer=window.setInterval(()=>setNow(Date.now()),1000);
    return ()=>window.clearInterval(timer);
  },[running]);
  useEffect(() => {
    if (!jobId) return;
    let active = true;
    let timer:number|undefined;
    async function poll() {
      try {
        const result = await integration<Job>('cloud-status', { job_id:jobId });
        if (!active) return;
        if (!job && initial && title && result.status !== 'running' && result.query &&
            (result.query.title.toLowerCase() !== title.trim().toLowerCase() || result.query.artist.toLowerCase() !== artist.trim().toLowerCase())) {
          setJobId(''); return;
        }
        setJob(result);
        if (!initial && !job && result.query && !queryEdited.current) {
          setTitle(result.query.title);setArtist(result.query.artist);
          setRecording(['Original album release','Supplied audio reference'].includes(result.query.recording) ? '' : result.query.recording);
          setAudioReferenceUrl(result.query.audio_reference_url || '');
        }
        if (result.status === 'running') timer = window.setTimeout(poll, 3000);
      } catch (failure) {
        if (active) {
          setError((failure instanceof Error ? failure.message : 'Progress unavailable.')+' Reconnecting to the saved job…');
          timer=window.setTimeout(poll,5000);
        }
      }
    }
    void poll();
    return () => { active = false; window.clearTimeout(timer); };
  }, [jobId, job?.status]);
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
  const sameQuery=job?.query?.title.toLowerCase()===title.trim().toLowerCase() && job.query.artist.toLowerCase()===artist.trim().toLowerCase()
    && referenceKey(job.query.audio_reference_url||'')===referenceKey(audioReferenceUrl)
    && job.query.recording===(recording.trim() || (audioReferenceUrl.trim()?'Supplied audio reference':'Original album release'));
  const canResume = Boolean(job && sameQuery && ['incomplete','interrupted','failed'].includes(job.status));
  async function start(event:FormEvent) {
    event.preventDefault();
    if (running || !connection.available) return;
    const previousJob=job;
    setSubmitting(true); setError(''); setJob(null); setJobId('');
    try {
      const input = { title, artist, recording, audio_reference_url:audioReferenceUrl };
      const result = await integration<Job>('research-start', canResume && previousJob?.query
        ? { ...previousJob.query, job_id:previousJob.id, resume:true }
        : { ...input, job_id:crypto.randomUUID() });
      localStorage.setItem(storage, result.id); setJobId(result.id); setJob(result);
    } catch (failure) {
      setJob(previousJob); setJobId(previousJob?.id || '');
      setError(failure instanceof Error ? failure.message : 'Research could not start.');
    }
    finally { setSubmitting(false); }
  }
  return <Modal title="Research song" onClose={onClose}>
    <p>Find the song’s structure, key, tempo, chords and lyrics, then analyse the selected recording in the cloud and build a playable bar map. Timing estimates and unresolved checks remain visible.</p>
    <form className="song-research-form" onSubmit={start}>
      <label>Song title<input required maxLength={240} value={title} disabled={running} onChange={e=>{queryEdited.current=true;setTitle(e.target.value);}} /></label>
      <label>Artist<input required maxLength={240} value={artist} disabled={running} onChange={e=>{queryEdited.current=true;setArtist(e.target.value);}} /></label>
      <label>Version (optional)<input maxLength={240} value={recording} disabled={running} placeholder={audioReferenceUrl.trim()?'Version from your audio reference':'Original album release'} onChange={e=>{queryEdited.current=true;setRecording(e.target.value);}} />
        <span className="hint">Without a reference URL or version, use the original album recording.</span></label>
      <label>Audio reference URL (optional)<input type="url" maxLength={2048} value={audioReferenceUrl} disabled={running} placeholder="https://music.youtube.com/watch?v=…" onChange={e=>{queryEdited.current=true;setAudioReferenceUrl(e.target.value);}} />
        <span className="hint">Use a public YouTube or YouTube Music link. Its full recording takes priority, including video edits or live versions. If unavailable, research stops without substituting another recording.</span></label>
      {!connection.available && <p role="status">{connection.message}{' '}<NavLink to="/setup?section=openai" onClick={onClose}>Open Song lookup settings</NavLink></p>}
      {Boolean(connection.unavailable_providers?.length) && <p role="status">{connection.message}</p>}
      {job && <section className="research-progress" aria-label="Research progress">
        {job.query && <p><strong>{job.query.title}</strong> · {job.query.artist}</p>}
        {job.query?.audio_reference_url && <p className="hint">Selected audio: <a href={job.query.audio_reference_url} target="_blank" rel="noreferrer">Your supplied reference</a></p>}
        <p role="status"><strong>{job.status === 'incomplete' ? 'Partial result · ' : ''}</strong>{job.message}</p>
        {(running || elapsed>0) && <p className="hint">Elapsed {clock(Number.isFinite(elapsed)?elapsed:0)}{job.timeout_seconds ? ` · Up to ${clock(job.timeout_seconds)} per attempt` : ''}</p>}
        {running && <p className="hint">You can close this window. Research continues on the Pi using cloud services.</p>}
        {completeness && <dl className="research-summary">
          <div><dt>Tempo</dt><dd>{completeness.bpm ? `${completeness.bpm} BPM` : 'Missing'}</dd></div>
          <div><dt>Key</dt><dd>{completeness.key || 'Missing'}</dd></div>
          <div><dt>Structure</dt><dd>{completeness.sections ? `${completeness.sections} sections` : 'Missing'}</dd></div>
          <div><dt>Bars</dt><dd>{completeness.total_bars ?? 'Missing'}</dd></div>
          <div><dt>Lyrics</dt><dd>{completeness.text_rows} lines{completeness.unplaced_lyric_rows ? ` · ${completeness.unplaced_lyric_rows} unplaced` : ''}</dd></div>
          <div><dt>Chords</dt><dd>{completeness.chord_events || 'Missing'}</dd></div>
        </dl>}
        <details open className="research-activity"><summary>Activity log</summary>
          <ol role="log" aria-label="Research activity" aria-live="polite">
            {(job.activity?.length ? job.activity : [{time:job.created_at || '',elapsed_seconds:0,message:job.message}]).map((event,i)=><li key={i}>
              <time title={event.time}>{clock(event.elapsed_seconds)}</time><span>{event.message}</span>
            </li>)}
          </ol>
          <button type="button" disabled={downloading} onClick={()=>void downloadLog()}><Download size={16}/>{downloading?'Preparing log…':'Download full log'}</button>
          <p className="hint">Includes prompts, responses, source checks and usage. Credentials are removed.</p>
        </details>
        {job.quality?.issues.map((issue,i)=><p className="notice" key={i}>{issue}</p>)}
        {job.status !== 'running' && <p className="hint">API usage estimate: ${job.results.reduce((sum,r)=>sum+(r.usage_priced_usd||0),0).toFixed(3)}. Provider billing may differ.</p>}
        {job.shared_budget && <p className="hint">Shared trial allowance remaining: ${job.shared_budget.remaining_guard_usd.toFixed(2)} of ${job.shared_budget.limit_usd.toFixed(2)}, after conservative reservations. Cached analysis is reused.</p>}
      </section>}
      <p className="hint">Research saves partial results. Resume to reuse finished work and continue missing checks under the shared $5 trial limit.</p>
      <div className="dialog-actions"><button type="button" onClick={onClose}>Close</button>
        {job?.song && sameQuery && !running && <button type="button" onClick={()=>onResult(job.song!)}>{job.status==='incomplete'?'Review partial draft':'Review researched song'}</button>}
        <button className="primary" disabled={running || !connection.available}><Search size={16}/>{running ? 'Researching…' : canResume ? 'Resume research' : job && sameQuery ? 'Run new research' : 'Research song'}</button>
      </div>
    </form>
  </Modal>;
}
