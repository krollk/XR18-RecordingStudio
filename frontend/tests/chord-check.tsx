// Local-only controls exercise the production renderer without audio or API access.
import { useMemo, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import { SongLyrics } from "../src/SongLyrics";
import { ChordEditor } from "../src/ChordEditor";
import type { Song, SongPosition, ChordEvent } from "../src/song-types";
import type { SongClockFeed } from "../src/song-clock";
import "../src/tokens.css";
import "../src/style.css";
import "../src/songs.css";

const change = (chord:string, bar:number, beat=1):ChordEvent => ({chord,bar,beat,start_seconds:null,timing_basis:"estimated",source_url:"https://example.com/test-chart"});
const initial:Song = {
  id:"test",title:"Playback verification",artist:"Synthetic test fixture",recording:"No audio connected",
  bpm:120,key:"E major",meter:"4/4",pulse:"dotted",first_downbeat_seconds:0,
  arrangement:{cues:[],sections:[
    {id:"verse",name:"Verse",bars:2,bpm:null,meter:null,spoken_label:"",start_bar:1,
     lyrics:[{text:"First test phrase",start_bar:1,start_beat:1},{text:"Second test phrase",start_bar:2,start_beat:1}],
     chords:[change("E",1),change("A",1,3),change("B7",2)]},
    {id:"solo",name:"Instrumental",bars:2,bpm:null,meter:null,spoken_label:"",lyrics:[],chords:[change("D",1),change("E",2)]},
    {id:"outro",name:"Unknown outro",bars:null,bpm:null,meter:null,spoken_label:"",lyrics:[{text:"Visible despite unknown length"}],chords:[{...change("Em",1),bar:null,beat:null}]}
  ]}
};
function Check() {
  const [song,setSong]=useState(initial),[offset,setOffset]=useState(0),[label,setLabel]=useState("Stopped"),[running,setRunning]=useState(false);
  const position=useRef<SongPosition>({phase:"song",song_bar:1,section_bar:1,beat:1,beats:4,bpm:120,meter:"4/4",offset:0,section_id:"verse",section_name:"Verse",section_bars:2,upcoming:"",total_bars:4,count_in_bar:0,count_in_bars:0,cue:""});
  const feed=useMemo(()=>({read:()=>({...position.current,beat_fraction:0}),readDelayed:()=>null}) as unknown as SongClockFeed,[]);
  function seek(bar:number,beat=1) {position.current={...position.current,song_bar:bar,beat,section_id:bar>2?"solo":"verse",section_bar:bar>2?bar-2:bar};setLabel(`Bar ${bar}, beat ${beat}`);setRunning(true);}
  return <main style={{maxWidth:1000,margin:"24px auto",padding:16}}>
    <h1>Lyrics + chords</h1><p>Synthetic playback check · no audio or mixer connection</p>
    <div className="button-row">
      <button onClick={()=>seek(1)}>Bar 1 beat 1</button><button onClick={()=>seek(1,3)}>Bar 1 beat 3</button><button onClick={()=>seek(2)}>Bar 2</button><button onClick={()=>seek(2,3)}>Bar 2 beat 3</button><button onClick={()=>seek(3)}>Instrumental</button>
      <button onClick={()=>{setRunning(false);setLabel("Stopped");}}>Stop</button>
      <button onClick={()=>setOffset(offset?0:1000)}>Lyric delay {offset} ms</button>
    </div><p role="status">{label}</p>
    <SongLyrics song={song} feed={feed} runId={running?"fixture":undefined} offsetMs={offset}/>
    <ChordEditor chords={song.arrangement!.sections[0].chords} onChange={chords=>setSong({...song,arrangement:{...song.arrangement!,sections:song.arrangement!.sections.map((s,i)=>i? s:{...s,chords})}})}/>
  </main>;
}
createRoot(document.getElementById("root")!).render(<Check/>);
