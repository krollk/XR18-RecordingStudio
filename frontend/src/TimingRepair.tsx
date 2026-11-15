import {useEffect,useState,useRef} from 'react';
import {api} from './api';
import type {Song,SongLibrary} from './song-types';
type Row={index:number;text:string;status:string;reasons:string[];start_seconds?:number};
type Chord={chord:string;bar:number;beat:number;start_seconds:number};
type Result={section_id:string;name:string;rows?:Row[];error?:string;lyric_error?:string;chord_error?:string;chords?:{events:Chord[];unresolved:{start_seconds:number;reason:string;candidate?:string}[];basis:string;beat_check?:{median_onset_offset_seconds:number|null}}};
type Job={id:string;status:string;message:string;sections?:Result[];stale?:boolean;choices?:Record<string,string>;applied?:string[]};
type Health={affected_ids:string[];sections:{id:string;name:string;reasons:string[];unresolved:string[]}[];latest:Job|null};
export function TimingRepair({song,library,onSaved,disabled}:{song:Song;library:SongLibrary|null;onSaved:(v:SongLibrary)=>void;disabled:boolean}) {
  const audio=useRef<HTMLAudioElement|null>(null);
  const [preview,setPreview]=useState<{audio:string;start_seconds:number;onset_seconds:number;label:string}|null>(null);
  const [health,setHealth]=useState<Health|null>(null),[job,setJob]=useState<Job|null>(null);
  const [error,setError]=useState(''),[busy,setBusy]=useState(false),[selected,setSelected]=useState<string[]>([]);
  const saved=library?.songs.find(s=>s.id===song.id),dirty=JSON.stringify(saved)!==JSON.stringify(song);
  useEffect(()=>{
    let stopped=false;
    const timer=setTimeout(()=>{api<Health>('songs',{action:'timing-repair-inspect',song}).then(value=>{
      if(stopped)return;setHealth(value);setSelected(value.affected_ids);setJob(value.latest);
    }).catch(e=>{if(!stopped)setError(String(e))})},300);
    return ()=>{stopped=true;clearTimeout(timer)};
  },[song,library?.revision]);
  useEffect(()=>{
    if(job?.status!=='running')return;
    let stopped=false,pending=false;
    const timer=setInterval(()=>{if(pending)return;pending=true;api<Job>('songs',{action:'timing-repair-status',id:job.id}).then(v=>{if(!stopped)setJob(v)}).catch(e=>{if(!stopped)setError(String(e))}).finally(()=>{pending=false})},1800);
    return ()=>{stopped=true;clearInterval(timer)};
  },[job?.id,job?.status]);
  async function command(action:string,extra:Record<string,unknown>={}){
    setBusy(true);setError('');
    try{
      let current=library;
      if(action==='start'&&dirty&&current){
        current=await api<SongLibrary>('songs',{action:'save',revision:current.revision,songs:current.songs.map(s=>s.id===song.id?song:s)});
        onSaved(current);
      }
      const result=await api<Job|SongLibrary>('songs',{action:'timing-repair-'+action,id:job?.id,song_id:song.id,section_ids:selected,revision:current?.revision,...extra});
      if('songs' in result){onSaved(result);setJob(null)}else setJob(result);
    }catch(e){setError(e instanceof Error?e.message:String(e))}finally{setBusy(false)}
  }
  useEffect(()=>{audio.current?.pause();setPreview(null)},[song.id,job?.id]);  useEffect(()=>{    const player=audio.current;    if(!preview||!player)return;    player.load();    void player.play().catch(()=>setError('Press Play in the recording player to hear this excerpt.'));  },[preview]);
  async function listen(item:string,label:string){
    setBusy(true);setError('');audio.current?.pause();
    try{
      const value=await api<{audio:string;start_seconds:number;onset_seconds:number}>('songs',{action:'timing-repair-listen',id:job?.id,item,revision:library?.revision});
      setPreview({...value,label});
    }catch(e){setError(e instanceof Error?e.message:String(e))}finally{setBusy(false)}
  }
  function reviewControls(item:string,label:string,supported:boolean,hasTime:boolean){
    const applied=job?.applied?.includes(item),choice=job?.choices?.[item]||'pending';
    const locked=busy||disabled||dirty||!!job?.stale;
    return <div role="group" aria-label={`Review ${label}`}>
      <button disabled={locked||!hasTime} onClick={()=>listen(item,label)}>Listen</button>
      <button disabled={locked||applied||!supported} aria-pressed={choice==='accept'} onClick={()=>command('review',{item,choice:'accept'})}>Accept</button>
      <button disabled={locked||applied} aria-pressed={choice==='defer'} onClick={()=>command('review',{item,choice:'defer'})}>Defer</button>
      <span>{applied?'Applied':choice==='accept'?'Accepted · not applied':choice==='defer'?'Deferred for review':'Awaiting review'}</span>
    </div>;
  }
  const accepted=Object.entries(job?.choices||{}).filter(([key,value])=>value==='accept'&&!job?.applied?.includes(key)).length;
  const running=job?.status==='running',results=job?.sections||[];
  const unresolved=results.reduce((n,s)=>n+(s.rows||[]).filter(r=>r.status!=='proposed').length+(s.chords?.unresolved.length||0)+(s.error||s.lyric_error||s.chord_error?1:0),0);
  if(!song.arrangement)return null;
  return <section className="song-panel timing-repair" aria-label="Timing repair">
    <strong>{health?.affected_ids.length?`Timing needs repair in ${health.affected_ids.length} sections`:'Recording timing checks'}</strong>
    <p>{health?.affected_ids.length?'Edits or missing timing affect playback. Research the affected sections together; your order, bar lengths and lyric placement stay fixed.':'Research lyrics and chords against the synced recording when timing sounds wrong.'}</p>
    <button disabled={busy||disabled||running||!selected.length} onClick={()=>command('start')}>{dirty?'Save edits & research timing':`Research ${selected.length} selected sections`}</button>
    <details><summary>Choose sections and see detected issues</summary>
      {health?.sections.map(s=><label key={s.id} style={{display:'block'}}><input type="checkbox" checked={selected.includes(s.id)} disabled={busy||running} onChange={e=>setSelected(ids=>e.target.checked?[...ids,s.id]:ids.filter(id=>id!==s.id))}/>{s.name} {s.reasons.join(' ')} {s.unresolved.length>0&&'Unresolved material remains for review.'}</label>)}
      <p>Lyric excerpts go to ElevenLabs using included credits. Chords are analysed locally. Listen plays the retained recording on this browser. Accept and Defer save review choices only. Apply accepted changes updates only accepted lyrics and chord intervals. Other material stays unchanged; Undo restores the previous version.</p>
    </details>
    {preview&&<div aria-label="Recording excerpt"><strong>{preview.label}</strong><p>Recording {preview.start_seconds.toFixed(2)}s · proposed change at {preview.onset_seconds.toFixed(2)}s. Listen on this browser.</p><audio ref={audio} controls autoPlay src={preview.audio} onError={()=>setError('The recording excerpt could not play. Try Listen again.')} /></div>}
    {job&&<><p role="status">{job.message}</p>
      {job.stale&&<p role="alert">The song changed since this research. Research again before accepting.</p>}
      {job.status==='ready'&&<><p>{results.length} sections researched; {unresolved} items or passages need review. {job.applied?.length?`${job.applied.length} accepted changes applied.`:'Nothing has been applied.'}</p>
        {results.map(s=><details key={s.section_id}><summary>{s.name} · {(s.rows||[]).filter(r=>r.status==='proposed').length} lyric proposals · {s.chords?.events.length||0} chord proposals</summary>
          {[s.error,s.lyric_error,s.chord_error].filter(Boolean).map((e,i)=><p key={i} role="alert">{e}</p>)}
          <ul>{s.rows?.map(r=><li key={r.index}><strong>{r.status==='proposed'?'Proposed':'Needs review'} · {r.text}</strong>{r.start_seconds!=null&&` · ${r.start_seconds.toFixed(2)}s`} {r.reasons.join(' ')}{reviewControls(`${s.section_id}:lyric:${r.index}`,`${s.name} lyric ${r.index+1}`,r.status==='proposed',r.start_seconds!=null)}</li>)}</ul>
          {s.chords&&<><p>{s.chords.basis}</p><ul>{s.chords.events.map((c,i)=><li key={i}><strong>{c.chord}</strong> · bar {c.bar}, beat {c.beat.toFixed(2)} · {c.start_seconds.toFixed(2)}s{reviewControls(`${s.section_id}:chord:${i}`,`${s.name} chord ${i+1}: ${c.chord}`,true,true)}</li>)}</ul>
            <ul>{s.chords.unresolved.map((r,i)=><li key={i}>Needs review · {r.candidate||'Unknown chord'} · {r.start_seconds.toFixed(2)}s. {r.reason}{reviewControls(`${s.section_id}:uncertain:${i}`,`${s.name} uncertain chord ${i+1}`,false,true)}</li>)}</ul>
            <p>Local beat check: {s.chords.beat_check?.median_onset_offset_seconds==null?'insufficient percussive evidence':`${(s.chords.beat_check.median_onset_offset_seconds*1000).toFixed(0)} ms median onset difference from the synced grid`}. This alone does not verify section identity.</p></>}
        </details>)}
        <button disabled={busy||disabled||dirty||job.stale||!accepted} onClick={()=>command('apply-selected')}>Apply accepted changes ({accepted})</button>
      </>}
      {['running','ready'].includes(job.status)&&<button disabled={busy} onClick={()=>command('cancel')}>{running?'Cancel research':'Reject proposals'}</button>}
    </>}
    {error&&<p role="alert">{error}</p>}
  </section>;
}
