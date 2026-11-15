import type { Song } from './song-types';
import type { ReferenceInfo } from './useReferencePlayback';

// Diagnostics only. Playback uses the song's normal transport controls.
export function ReferencePlayback({song,info}:{song:Song;info:ReferenceInfo|null}) {
  return <details className="reference-alignment-details">
    <summary>Reference alignment details · {info?.timing||'checking'}</summary>
    <p>{info?.review?.summary||info?.message||'Checking reference audio…'}</p>
    {!!info?.review?.sections?.length&&<ul>{info.review.sections.map(entry=><li key={entry.section_id}>
      <strong>{song.arrangement?.sections.find(s=>s.id===entry.section_id)?.name||entry.section_id}</strong>: {entry.note}
    </li>)}</ul>}
    {!!info?.review?.limitations?.length&&<ul>{info.review.limitations.map((note,i)=><li key={i}>{note}</li>)}</ul>}
    {!!info?.review?.unmapped_ranges?.length&&<p>Audio-only passages: {info.review.unmapped_ranges.map(r=>`${r.start.toFixed(2)}–${r.end.toFixed(2)} s`).join('; ')}.</p>}
    {!!info?.warnings?.length&&<ul>{info.warnings.map((warning,i)=><li key={i}>{warning}</li>)}</ul>}
  </details>;
}
