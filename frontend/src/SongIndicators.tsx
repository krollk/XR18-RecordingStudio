import {useEffect, useMemo, useState} from 'react';
import {Headphones, BookOpen} from 'lucide-react';
import {api} from './api';
import {lyricTimeline} from './lyric-timeline';
import {laneAccepted} from './timing-acceptance';
import {listenerStatus} from './listener-status';
import type {Song} from './song-types';
import type {ReferenceInfo} from './useReferencePlayback';

// Coalesce the catalog rows mounted in one render into one request. Responses
// remain owned by each mounted hook; no cross-library result cache is retained.
let queued: {id:string;resolve:(value:ReferenceInfo)=>void;reject:(error:unknown)=>void}[]=[];
let scheduled=false;
function savedSummary(id:string):Promise<ReferenceInfo> {
  return new Promise((resolve,reject)=>{
    queued.push({id,resolve,reject});
    if(scheduled)return;
    scheduled=true;
    queueMicrotask(()=>{
      const batch=queued;queued=[];scheduled=false;
      void api<{summaries:Record<string,ReferenceInfo & {error?:string}>}>('songs',{
        action:'reference-summaries',song_ids:[...new Set(batch.map(item=>item.id))],
      }).then(({summaries})=>{
        for(const item of batch){
          const value=summaries[item.id];
          if(!value||value.error)item.reject(new Error(value?.error||'Reference status unavailable'));
          else item.resolve(value);
        }
      }).catch(error=>{for(const item of batch)item.reject(error);});
    });
  });
}

export function useSongReferenceStatus(song:Song,playing:boolean,referenceRun:boolean) {
  const [reference,setReference]=useState<ReferenceInfo|null>(null);
  const [failed,setFailed]=useState(false);
  const identified=!!song.audio_quality?.source_manifest?.audio_sha256;
  useEffect(()=>{
    let disposed=false,timer:ReturnType<typeof setTimeout>;
    setReference(null);setFailed(false);
    const refresh=async()=>{
      try {
        const value=await savedSummary(song.id);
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
  const {lineCount, timed, reviewed} = useMemo(()=>{
    const timeline = lyricTimeline(song);
    const sections = (song.arrangement?.sections || []).filter(section=>section.lyrics.some(line=>line.text?.trim()));
    return {lineCount:timeline.lines.filter(line=>line.line.text?.trim()).length, timed:timeline.timed.length,
      reviewed:song._catalog ? song._lyrics_reviewed : sections.length>0 && sections.every(section=>laneAccepted(song,section,'lyrics'))};
  },[song]);
  const identified=!!song.audio_quality?.source_manifest?.audio_sha256;
  const active=playing&&referenceRun&&!!reference?.position;
  const paused=active&&reference?.position?.paused;
  const verified=listenerStatus(song,reference)==='checked';
  const verification=reference?.verification;
  const sections=song.arrangement?.sections || [];
  const checked=sections.filter(section=>verification?.sections.includes(section.id)).length;
  const referenceReview=verification?.available && sections.length ? `${checked} of ${sections.length} sections checked by ear` : 'timing unverified';
  const refText=failed?'Reference status unavailable':!identified?'No reference recording':!reference?'Checking reference recording':
    active?(paused?'Reference paused':reference?.live_options?.reference===false?'Reference muted':'Reference playing'):
    reference.asset==='retained'?(reference.timing==='missing'?'Reference available · no matching timing map':
      verified?'Reference checked by ear':`Reference available · ${referenceReview}`):'Reference recording unavailable';
  const complete=lineCount>0&&timed===lineCount;
  const lyricText=!lineCount?'No lyrics':!timed?'Lyrics present · no sync timing':
    active&&!reference?.position?.anchor?'Lyric sync waiting · audio-only passage':
    playing?(paused?'Lyric sync paused':'Lyric sync running')+(complete?(reviewed?' · lyrics reviewed':' · timing unverified'):' · partial timing'):
    complete?(reviewed?'Lyrics reviewed · all lines timed':'Lyrics timed · review pending'):
      `${reviewed?'Lyrics reviewed':'Lyrics partly timed'} · ${timed} of ${lineCount} lines timed`;
  const refTone=active&&!paused&&reference?.live_options?.reference!==false?'active':reference?.asset==='retained'?(verified?'verified':'ready'):'missing';
  const lyricTone=playing&&complete&&!paused&&(!referenceRun||!!reference?.position?.anchor)?'active':timed?(reviewed&&complete?'verified':'ready'):'missing';
  return <span className="song-indicators" role="group" aria-label="Reference and lyric status">
    <button type="button" className={`song-indicator ${refTone}`} aria-label={`Open reference alignment: ${refText}`} title={refText} onClick={e=>{e.stopPropagation();onReference();}}><Headphones size={17}/><span className="song-indicator-tip">{refText}</span></button>
    <button type="button" className={`song-indicator ${lyricTone}`} aria-label={`Open lyrics: ${lyricText}`} title={lyricText} onClick={e=>{e.stopPropagation();onLyrics();}}><BookOpen size={17}/><span className="song-indicator-tip">{lyricText}</span></button>
  </span>;
}
