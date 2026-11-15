import {useEffect, useMemo, useState} from 'react';
import {Headphones, BookOpen} from 'lucide-react';
import {api} from './api';
import {lyricTimeline} from './lyric-timeline';
import type {Song} from './song-types';
import type {ReferenceInfo} from './useReferencePlayback';

export function useSongReferenceStatus(song:Song,playing:boolean,referenceRun:boolean) {
  const [reference,setReference]=useState<ReferenceInfo|null>(null);
  const [failed,setFailed]=useState(false);
  const identified=!!song.audio_quality?.source_manifest?.audio_sha256;
  useEffect(()=>{
    let disposed=false,timer:ReturnType<typeof setTimeout>;
    setReference(null);setFailed(false);
    const refresh=async()=>{
      try {
        const value=await api<ReferenceInfo>('songs',{action:'reference-status',song});
        if(!disposed){setReference(value);setFailed(false);}
      } catch {if(!disposed)setFailed(true);}
      if(!disposed&&playing&&referenceRun)timer=setTimeout(refresh,1500);
    };
    if(identified)void refresh();
    return ()=>{disposed=true;clearTimeout(timer);};
  },[song,identified,playing,referenceRun]);
  return {reference,failed};
}

export function SongIndicators({song,playing,referenceRun,onReference,onLyrics,reference,failed}:{song:Song;playing:boolean;referenceRun:boolean;onReference:()=>void;onLyrics:()=>void;reference:ReferenceInfo|null;failed:boolean}) {
  const timeline=useMemo(()=>lyricTimeline(song),[song]);
  const lines=timeline.lines.filter(l=>l.line.text?.trim());
  const identified=!!song.audio_quality?.source_manifest?.audio_sha256;
  const active=playing&&referenceRun&&!!reference?.position;
  const paused=active&&reference?.position?.paused;
  const refText=failed?'Reference status unavailable':!identified?'No reference recording':!reference?'Checking reference recording':
    active?(paused?'Reference paused':reference?.live_options?.reference===false?'Reference muted':'Reference playing'):
    reference.asset==='retained'?(reference.timing==='missing'?'Reference available · no matching timing map':'Reference available · timing unverified'):'Reference recording unavailable';
  const complete=lines.length>0&&timeline.timed.length===lines.length;
  const lyricText=!lines.length?'No lyrics':!timeline.timed.length?'Lyrics present · no sync timing':
    active&&!reference?.position?.anchor?'Lyric sync waiting · audio-only passage':
    playing?(paused?'Lyric sync paused':'Lyric sync running')+(complete?' · timing unverified':' · partial timing'):
    complete?'Lyrics timed · sync unverified':`Lyrics partly timed · ${timeline.timed.length} of ${lines.length} lines`;
  const refTone=active&&!paused&&reference?.live_options?.reference!==false?'active':reference?.asset==='retained'?'ready':'missing';
  const lyricTone=playing&&complete&&!paused&&(!referenceRun||!!reference?.position?.anchor)?'active':timeline.timed.length?'ready':'missing';
  return <span className="song-indicators" role="group" aria-label="Reference and lyric status">
    <button type="button" className={`song-indicator ${refTone}`} aria-label={`Open reference alignment: ${refText}`} title={refText} onClick={e=>{e.stopPropagation();onReference();}}><Headphones size={17}/><span className="song-indicator-tip">{refText}</span></button>
    <button type="button" className={`song-indicator ${lyricTone}`} aria-label={`Open lyrics: ${lyricText}`} title={lyricText} onClick={e=>{e.stopPropagation();onLyrics();}}><BookOpen size={17}/><span className="song-indicator-tip">{lyricText}</span></button>
  </span>;
}
