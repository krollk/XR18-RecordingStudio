import { useMemo, useState } from "react";
import { Modal } from "./Modal";
import { lyricTimeline } from "./lyric-timeline";
import { assignLyricToSection } from "./song-draft";
import type { LyricLine, Song } from "./song-types";
import type { TimingKind, TimingWarnings } from "./section-timing-warnings";

const sameWordsKey = (text: string) => text.trim().toLowerCase().replace(/[’‘]/g, "'").replace(/\s+/g, " ");

export function SongBookReview({ song, warnings, locked, dirty, onChange, onTiming, onDuplicate, onSave, onClose, restoreFocus }: {
  song: Song;
  warnings: ReadonlyMap<string, TimingWarnings>;
  locked: boolean;
  dirty: boolean;
  onChange: (song: Song) => void;
  onTiming: (sectionId: string, kind: TimingKind) => void;
  onDuplicate: (line: LyricLine, index: number, sectionId?: string) => void;
  onSave: () => void;
  onClose: () => void;
  restoreFocus: () => HTMLElement | null;
}) {
  const [choice, setChoice] = useState<{ line: LyricLine; index: number; sectionId: string }>();
  const [notice, setNotice] = useState("");
  const [duplicate, setDuplicate] = useState<LyricLine>();
  const sections = song.arrangement?.sections ?? [];
  const unassigned = (Array.isArray(song.unplaced_lyrics) ? song.unplaced_lyrics : [])
    .map((line, index) => ({ line, index })).filter(({ line }) => typeof line?.text === "string" && line.text.trim());
  const occurrences = useMemo(() => {
    const found = new Map<string, string[]>();
    const names = new Map(song.arrangement?.sections.map((part, i) => [part.id, `${i + 1}. ${part.name}`]));
    for (const row of lyricTimeline(song).timed) {
      const key = sameWordsKey(row.line.text!);
      const label = `${names.get(row.sectionId)} · line ${row.index + 1} · song bar ${Math.floor(row.start!) + 1}`;
      const matches = found.get(key);
      if (matches) matches.push(label);
      else found.set(key, [label]);
    }
    return found;
  }, [song]);
  function duplicateAction(line: LyricLine, index: number, label: string, sectionId?: string) {
    const matches = occurrences.get(sameWordsKey(line.text!));
    return <>
      {!!matches?.length && <details><summary>{matches.length} timed {matches.length === 1 ? "occurrence has" : "occurrences have"} the same words</summary>
        <ul>{matches.map(match => <li key={match}>{match}</li>)}</ul></details>}
      {duplicate === line ? <div>
        <p>Remove {label.toLowerCase()} from the saved chart as a duplicate? You can recover it in Version history.</p>
        <div className="actions">
          <button disabled={locked || dirty} onClick={() => { setNotice(""); onDuplicate(line, index, sectionId); }}>Confirm duplicate</button>
          <button disabled={locked} onClick={() => setDuplicate(undefined)}>Cancel</button>
        </div>
      </div> : <button type="button" disabled={locked || dirty} onClick={() => setDuplicate(line)}>Mark as duplicate</button>}
    </>;
  }
  function assignment(line: LyricLine, index: number, label: string, origin?: string) {
    if (!sections.some(part => part.id !== origin)) return null;
    const destination = choice?.line === line && choice.index === index ? choice.sectionId : "";
    return <div className="song-book-assignment">
      <label>Destination section<select aria-label={`Destination for ${label.toLowerCase()}: ${line.text}`} value={destination} disabled={locked}
        onChange={event => setChoice({ line, index, sectionId: event.target.value })}>
        <option value="">Choose section</option>
        {sections.map((part, i) => part.id !== origin && <option key={part.id} value={part.id}>{i + 1}. {part.name || "Unnamed section"}</option>)}
      </select></label>
      <button type="button" disabled={locked || !destination} onClick={() => {
        onChange(assignLyricToSection(song, index, line, destination, origin));
        setChoice(undefined);
        setNotice(`${label} assigned to ${sections.find(part => part.id === destination)?.name} in the draft.`);
      }}>{origin ? "Move in draft" : "Assign to draft"}</button>
    </div>;
  }
  return <Modal title={`Song book · ${song.title}`} onClose={onClose} restoreFocusFallback={restoreFocus} className="song-book-review">
    {unassigned.length > 0 && <section>
      <h3>Awaiting a section ({unassigned.length})</h3>
      <p>{sections.length ? "Choose where each line belongs. Save the song to keep your assignments." : "Add a section to the song to assign these lyrics."}</p>
      <ol>{unassigned.map(({ line, index }) => {
        const label = line.line_number != null ? `Source line ${line.line_number}` : `Unassigned line ${index + 1}`;
        return <li key={index}>
          <small>{label}</small><strong>{line.text}</strong>
          <p>{line.start_seconds != null ? `Source start: ${line.start_seconds} s.` :
            line.start_bar != null && line.start_beat != null ? `Source start: bar ${line.start_bar}, beat ${line.start_beat}.` : "No start time or beat is saved."}</p>
          {assignment(line, index, label)}
          {duplicateAction(line, index, label)}
        </li>;
      })}</ol>
    </section>}
    {unassigned.length > 0 && sections.length > 0 && ![...warnings.values()].some(w => w.unplacedLyrics) &&
      <p>All lyrics already assigned to sections have playable starts.</p>}
    {sections.map((part, i) => {
      const issues = warnings.get(part.id);
      if (!issues) return null;
      return <section key={part.id}><h3>{i + 1}. {part.name || "Unnamed section"}</h3>
        {(["lyrics", "chords"] as const).map(kind => issues[kind].length > 0 && <div key={kind}>
          <ol>{issues[kind].map(issue => <li key={issue.index}>
            <small>{kind === "lyrics" ? "Lyric line" : "Chord"} {issue.index + 1}</small>
            <strong>{issue.label}</strong><p>{issue.reason}</p>
            {kind === "lyrics" && issue.unplaced && <>
              {assignment(part.lyrics[issue.index], issue.index, `Line ${issue.index + 1} in ${part.name}`, part.id)}
              {duplicateAction(part.lyrics[issue.index], issue.index, `Line ${issue.index + 1} in ${part.name}`, part.id)}
            </>}
          </li>)}</ol>
          <button type="button" disabled={locked || dirty} onClick={() => onTiming(part.id, kind)}>
            Open {kind === "lyrics" ? "Lyrics" : "Chords"} timeline
          </button>
        </div>)}
      </section>;
    })}
    {!unassigned.length && !warnings.size && <p>No outstanding song book warnings.</p>}
    {dirty && <p>Save the song before marking a duplicate or opening a timing editor.</p>}
    <p role="status">{notice}</p>
    <div className="dialog-actions"><button type="button" onClick={onClose}>Return to song</button>
      {dirty && <button type="button" className="primary" disabled={locked} onClick={onSave}>Save song</button>}
    </div>
  </Modal>;
}
