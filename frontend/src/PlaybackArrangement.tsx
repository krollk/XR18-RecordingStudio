import { useMemo, useState } from "react";
import { ChevronDown } from "lucide-react";
import { Modal } from "./Modal";
import type { SongPosition, SongSection } from "./song-types";

export type PracticeJump = { available: (id: string) => boolean; jump: (id: string) => void };

export function PlaybackArrangement({ sections, position, completed, practiceJump, leadInBars = 0, openingBeats = 0 }: {
  sections: SongSection[]; position: SongPosition | null; completed: boolean; practiceJump?: PracticeJump;
  leadInBars?: number; openingBeats?: number;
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
  const counting = position?.phase === "count-in";
  const current = spans.find(s => s.section.id === position?.section_id) ?? (!position || counting ? spans[0] : undefined);
  const chosen = spans.find(s => s.section.id === preview);
  const countBeats = leadInBars * openingBeats;
  const elapsed = counting ? (position.count_in_bar - 1) * position.beats + position.beat : 0;
  const remaining = counting ? Math.max(1, position.count_in_bars * position.beats - elapsed + 1) : 0;
  const destination = current?.start != null ? `bar ${current.start + 1}` : current?.section.name;
  const leadPlayed = finished || bar !== null || (counting && current !== spans[0]) ? countBeats :
    Math.max(0, Math.min(countBeats, elapsed));
  const columns = spans.map(s => `minmax(0, ${s.bars}fr)`);
  if (countBeats > 0) columns.unshift(`minmax(1.25rem, ${leadInBars}fr)`);
  return <section className="playback-arrangement" aria-label="Song arrangement">
    <div className="playback-arrangement-caption">
      <button type="button" aria-haspopup="dialog" onClick={() => setPreview((current ?? spans[0]).section.id)}>
        Arrangement <ChevronDown size={13} aria-hidden="true"/>
      </button>
      {counting ? <span className="playback-click-count">{remaining} {remaining === 1 ? "click" : "clicks"} to {destination}</span> :
        total != null && <span>{finished || bar !== null ? `Bar ${finished ? total : bar} of ${total}` :
          [countBeats > 0 && `${countBeats}-click lead-in`, `${total} bars`].filter(Boolean).join(" · ")}</span>}
    </div>
    {(total != null || countBeats > 0) && <div className="playback-segments" style={{gridTemplateColumns: total == null ? "1fr" : columns.join(" ")}}>
      {countBeats > 0 && <div className="playback-lead-in" role="progressbar" aria-label="Lead-in"
        aria-valuemin={0} aria-valuemax={countBeats} aria-valuenow={leadPlayed} title={`Lead-in · ${countBeats} clicks`}>
        <span className="playback-track" data-done={leadPlayed === countBeats}><i style={{transform: `scaleX(${leadPlayed / countBeats})`}} /></span>
        <span className="section-long">Lead-in</span><span className="section-short" aria-hidden="true">In</span>
      </div>}
      {total != null && spans.map(({section, bars, start, end}) => {
        const fill = Math.max(0, Math.min(1, (progress - start!) / bars!));
        return <button key={section.id} type="button" aria-haspopup="dialog" aria-current={current?.section.id === section.id && !counting && !finished ? "step" : undefined}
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
