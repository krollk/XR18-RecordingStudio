import { useMemo, useState } from "react";
import { ChevronDown } from "lucide-react";
import { Modal } from "./Modal";
import type { SongPosition, SongSection } from "./song-types";

export type PracticeJump = { available: (id: string) => boolean; jump: (id: string) => void };

export function PlaybackArrangement({ sections, position, completed, practiceJump }: {
  sections: SongSection[]; position: SongPosition | null; completed: boolean; practiceJump?: PracticeJump;
}) {
  const [preview, setPreview] = useState<string | null>(null);
  const spans = useMemo(() => {
    let start: number | null = 0;
    return sections.map(section => {
      const bars = section.bars && section.bars > 0 ? section.bars : null;
      const end: number | null = start !== null && bars !== null ? start + bars : null;
      const span = { section, bars, start, end };
      start = end;
      return span;
    });
  }, [sections]);
  if (!spans.length) return null;
  const total = spans.at(-1)?.end;
  const finished = completed || position?.phase === "completed";
  const bar = position?.phase === "song" ? position.song_bar : null;
  const progress = finished ? total ?? 0 : bar !== null && position ? bar - 1 + (position.beat - 1) / position.beats : 0;
  const current = spans.find(s => s.section.id === position?.section_id);
  const chosen = spans.find(s => s.section.id === preview);
  return <section className="playback-arrangement" aria-label="Song arrangement">
    <div className="playback-arrangement-caption">
      <button type="button" aria-haspopup="dialog" onClick={() => setPreview((current ?? spans[0]).section.id)}>
        Arrangement <ChevronDown size={13} aria-hidden="true"/>
      </button>
      {total != null && <span>Bar {finished ? total : bar ?? "—"} of {total}</span>}
    </div>
    {total != null && <div className="playback-segments" style={{gridTemplateColumns: spans.map(s => `minmax(0, ${s.bars}fr)`).join(" ")}}>
      {spans.map(({section, bars, start, end}) => {
        const fill = Math.max(0, Math.min(1, (progress - start!) / bars!));
        return <button key={section.id} type="button" aria-haspopup="dialog" aria-current={current?.section.id === section.id && !finished ? "step" : undefined}
          aria-label={`${section.name}, bars ${start! + 1} to ${end}`} title={section.name} onClick={() => setPreview(section.id)}>
          <span className="playback-track" data-done={fill === 1}><i style={{transform: `scaleX(${fill})`}} /></span>
          <span className="section-long">{section.name}</span>
          <span className="section-short" aria-hidden="true">{section.name[0]}{section.name.match(/\d+/)?.[0]}</span>
        </button>;
      })}
    </div>}
    {chosen && <Modal title="Section preview" onClose={() => setPreview(null)} className="playback-preview">
      <label>Section <select value={chosen.section.id} onChange={e => setPreview(e.target.value)}>
        {sections.map(s => <option key={s.id} value={s.id}>{s.name}</option>)}
      </select></label>
      <p>{chosen.start !== null && chosen.end !== null ? `Bars ${chosen.start + 1}–${chosen.end} · ` : ""}
        {chosen.bars ? `${chosen.bars} bars` : "Bar count unavailable"}</p>
      <div className="actions"><button type="button" onClick={() => setPreview(null)}>Close</button>
        {practiceJump && <button type="button" className="primary" disabled={!practiceJump.available(chosen.section.id)}
          onClick={() => { practiceJump.jump(chosen.section.id); setPreview(null); }}>Jump here</button>}</div>
    </Modal>}
  </section>;
}
