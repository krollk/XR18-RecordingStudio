import { useEffect, useMemo, useRef, useState } from 'react';
import { api } from './api';
import type { Song, SongOptions, SongPosition } from './song-types';
export type Anchor = {seconds:number;section_id:string;bar:number;beat:number};
export type ReferenceInfo = {status_revision?:string; unchanged?:boolean;asset:string;audio_sha256?:string;timing:string;message:string;warnings?:string[];anchors:Anchor[];
  can_prepare_review?:boolean;
  section_gaps?: { previous: string; following: string }[];
  review?: {
    summary?: string;
    sections?: { section_id: string; note: string }[];
    limitations?: string[];
    unmapped_ranges?: { start: number; end: number; reason: string }[];
    edited_grid?: {
      state: "pending" | "provisional" | "reused";
      section_id: string;
      boundary_seconds: number | null;
      calibration: { offset_seconds: number; bpm: number } | null;
      sections?: Record<string, "pending" | "provisional" | "reused">;
    };
  };
  alignment?:{offset_seconds:number;bpm:number};saved_alignment?:{offset_seconds:number;bpm:number};
  alignment_dirty?:boolean;base_bpm?:number;live_options?:Partial<SongOptions>;
  position?:{run_id:string;song_id:string;seconds:number;paused:boolean;pending:boolean;anchor:Anchor|null;epoch?:number;
    count_in?:{bar:number;bars:number;beat:number;beats:number;bpm:number;section_id?:string;isolated?:boolean;start?:number;end?:number;interval?:number}|null}|null};
export function useReferencePlayback(song:Song|null,state:string,onSaved?:(songId:string)=>void) {
  const [info,setInfo]=useState<ReferenceInfo|null>(null),[busy,setBusy]=useState(false),[error,setError]=useState('');
  const [mixError,setMixError]=useState('');
  const signature=useMemo(()=>JSON.stringify(song),[song]);
  const mixQueue=useRef<{run_id:string;options:Partial<SongOptions>}|null>(null),mixSending=useRef(false);
  useEffect(()=>{
    let disposed=false,timer:ReturnType<typeof setTimeout>,loaded=false,revision:string|undefined;
    const refresh=async()=>{
      if(!song)return;
      try {
        if(loaded&&state==='songs') {
          const data=await api<{position:ReferenceInfo['position']}>('songs',{action:'reference-position'});
          if(!disposed)setInfo(prior=>prior?{...prior,position:data.position}:prior);
        } else {
          const data=await api<ReferenceInfo>('songs',{action:'reference-status',song,if_revision:revision});
          if(!disposed&&!data.unchanged)setInfo(data);
          revision=data.status_revision;loaded=true;
        }
        if(!disposed)setError('');
      } catch(e){if(!disposed)setError(String(e));}
      if(!disposed)timer=setTimeout(refresh,state==='songs'?100:1500);
    };
    setInfo(null);setError('');void refresh();
    return ()=>{disposed=true;clearTimeout(timer);};
  },[signature,state]);
  const position=info?.position?.song_id===song?.id?info?.position:null;
  const send=async(action:string,extra:object={})=>{
    if(!song)return;
    setBusy(true);setError('');
    try {
      await api('songs',{action:'reference-'+action,song,run_id:position?.run_id,...extra});
      if (action === 'save-alignment' || action === 'map') onSaved?.(song.id);
      setInfo(await api<ReferenceInfo>('songs',{action:'reference-status',song}));
    } catch(e){setError(String(e));throw e;} finally{setBusy(false);}
  };
  const mix=(options:Partial<SongOptions>)=>{
    if(!position)return;
    mixQueue.current={run_id:position.run_id,options:{...mixQueue.current?.options,...options}};
    if(mixSending.current)return;
    mixSending.current=true;
    void (async()=>{
      try {while(mixQueue.current){const next=mixQueue.current;mixQueue.current=null;
        await api('songs',{action:'reference-mix',...next});setMixError('');}}
      catch(e){setMixError('Live level update failed: '+String(e));mixQueue.current=null;}
      finally{mixSending.current=false;}
    })();
  };
  return {info,position,busy,error:mixError||error,send,mix};
}

export function referenceSongPosition(song:Song,info:ReferenceInfo|null):SongPosition|null {
  const cursor=info?.position,anchor=cursor?.anchor;
  if(cursor?.song_id===song.id && cursor?.count_in) {
    const c=cursor.count_in,sections=song.arrangement?.sections;
    const destination=c.section_id?sections?.find(s=>s.id===c.section_id):sections?.[0];
    return {phase:'count-in',section_id:destination?.id||'',section_name:destination?.name||'',section_bar:0,section_bars:destination?.bars||0,
      beat:c.beat,beats:c.beats,bpm:c.bpm,meter:destination?.meter||song.meter||'4/4',offset:0,song_bar:0,
      total_bars:song.arrangement?.sections.reduce((n,s)=>n+(s.bars||0),0)||0,count_in_bar:c.bar,count_in_bars:c.bars,
      upcoming:destination?.name||'',cue:''};
  }
  if(!cursor||cursor.song_id!==song.id||!anchor)return null;
  const sections=song.arrangement?.sections||[],index=sections.findIndex(s=>s.id===anchor.section_id);
  if(index<0)return null;
  const section=sections[index],meter=section.meter||song.meter||'4/4';
  const count=Number(meter.split('/')[0]);
  const pulses=song.pulse==='dotted'&&['6/8','9/8','12/8'].includes(meter)?count/3:count;
  const at=info.anchors.findIndex(a=>a.section_id===anchor.section_id&&a.bar===anchor.bar&&a.beat===anchor.beat);
  const interval=at>=0&&at+1<info.anchors.length?info.anchors[at+1].seconds-info.anchors[at].seconds:0;
  return {phase:'song',section_id:section.id,section_name:section.name,section_bar:anchor.bar,
    section_bars:section.bars||0,beat:anchor.beat,beats:pulses,bpm:interval>0?60/interval:0,meter,offset:0,
    song_bar:sections.slice(0,index).reduce((n,s)=>n+(s.bars||0),0)+anchor.bar,
    total_bars:sections.reduce((n,s)=>n+(s.bars||0),0),count_in_bar:0,count_in_bars:0,
    upcoming:sections[index+1]?.spoken_label||sections[index+1]?.name||'End of reference',cue:''};
}

// Reference lyrics follow confirmed recording time, never the ordinary click clock.
export function referenceLyricPosition(song:Song,info:ReferenceInfo|null):(SongPosition & {beat_fraction:number})|null {
  const cursor=info?.position;
  if(!cursor||cursor.song_id!==song.id||cursor.pending||cursor.count_in?.isolated)return null;
  // Native seeks round to samples; trust its confirmed anchor at that boundary.
  const seconds=cursor.anchor&&Math.abs(cursor.seconds-cursor.anchor.seconds)<0.00005 ? cursor.anchor.seconds : cursor.seconds;
  const anchors=info!.anchors;
  const origin=(anchors[0]?.seconds||0)-(info?.alignment?.offset_seconds||0);
  const scale=(info?.base_bpm||song.bpm||1)/(info?.alignment?.bpm||song.bpm||1);
  const transform=(t:number)=>origin+(t-origin)*scale+(info?.alignment?.offset_seconds||0);
  if(info?.review?.unmapped_ranges?.some(r=>seconds>=transform(r.start)&&seconds<transform(r.end)))return null;
  let lo=0,hi=anchors.length;
  while(lo<hi){const mid=(lo+hi)>>>1;if(anchors[mid].seconds<=seconds)lo=mid+1;else hi=mid;}
  const at=lo-1,anchor=anchors[at],next=anchors[at+1];
  if(!anchor||!next||next.seconds<=anchor.seconds)return null;
  const position=referenceSongPosition(song,{...info!,position:{...cursor,seconds,anchor}});
  if(!position)return null;
  return {...position,beat_fraction:Math.max(0,Math.min(1,(seconds-anchor.seconds)/(next.seconds-anchor.seconds)))};
}
