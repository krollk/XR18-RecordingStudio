import { Fragment, useLayoutEffect, useMemo, useRef, useState } from "react";
import { chordsForLine, type ChordEntry, type LyricEntry, type LyricTimeline } from "./lyric-timeline";
import type { Song } from "./song-types";

type ChartRow = { line: LyricEntry; chords: { entry: ChordEntry; fraction: number }[] };

export function chartRows(timeline: LyricTimeline, lines: LyricEntry[], includeHeld = false): ChartRow[] {
  const inlineIds = new Set<string>();
  const elapsed = (from: number, to: number) => timeline.sections.reduce((seconds, section) => {
    const bars = Math.max(0, Math.min(to, section.end) - Math.max(from, section.start));
    const bpm = Number.isFinite(section.bpm) && section.bpm > 0 ? section.bpm : 120;
    return seconds + bars * section.pulses * 60 / bpm;
  }, 0);
  return lines.map(line => {
    const { start, end } = line;
    if (start === null || end === null || end <= start) return { line, chords: [] };
    const duration = elapsed(start, end);
    const chords = [];
    for (const entry of chordsForLine(timeline, line)) {
      if (entry.start === null || (!includeHeld && inlineIds.has(entry.id))) continue;
      inlineIds.add(entry.id);
      const fraction = duration > 0 ? elapsed(start, entry.start) / duration : 0;
      chords.push({ entry, fraction });
    }
    return { line, chords };
  });
}

export function ShowtimeChordChip({ entry, current, showUntimed = false, timing }: {
  entry: ChordEntry; current: boolean; showUntimed?: boolean; timing?: string;
}) {
  const basis = entry.chord.timing_basis === "estimated" ? "Estimated timing" : "Chart timing";
  return <span className="showtime-chord-chip" aria-current={current || undefined}
    title={entry.start === null ? "Chord timing unavailable" : basis}>
    <strong>{entry.chord.chord}</strong>
    {timing && <small>{timing}</small>}
    {showUntimed && entry.start === null && <small>Untimed</small>}
  </span>;
}

function ChordSequence({ chords, timeline, activeChord, showUntimed }: {
  chords: ChordEntry[]; timeline: LyricTimeline; activeChord?: string | null; showUntimed: boolean;
}) {
  return <div className="showtime-chord-sequence showtime-timed-chords" role="group" aria-label="Chord changes">
    {chords.map(entry => {
      const span = timeline.sections.find(({ section }) => section.id === entry.sectionId);
      const bar = entry.start === null ? null : Math.floor(entry.start);
      const beat = entry.start !== null && bar !== null && span
        ? Math.round((1 + (entry.start - bar) * span.pulses) * 100) / 100 : null;
      return <ShowtimeChordChip key={entry.id} entry={entry} current={entry.id === activeChord} showUntimed={showUntimed}
        timing={bar !== null && beat !== null ? `Bar ${bar + 1} · Beat ${beat}` : undefined} />;
    })}
  </div>;
}

export function ShowtimeChartRow({ row, active, next, activeChord }: {
  row: ChartRow; active: boolean; next?: boolean; activeChord: string | null;
}) {
  const { line, chords } = row;
  return <div className="showtime-lyric-entry" data-line-id={line.id}>
    {chords.length > 0 && <div className="showtime-inline-chords" role="group" aria-label="Chords for this line">
      {chords.map(({ entry, fraction }, index) => <Fragment key={entry.id}>
        <span aria-hidden="true" style={{ flexGrow: fraction - (chords[index - 1]?.fraction ?? 0) }} />
        <ShowtimeChordChip entry={entry} current={entry.id === activeChord} />
      </Fragment>)}
      <span aria-hidden="true" style={{ flexGrow: 1 - (chords.at(-1)?.fraction ?? 0) }} />
    </div>}
    <p className="showtime-lyric-row" aria-current={active || undefined} data-upcoming={next || undefined}>
      <span className="showtime-lyric-sizing" aria-hidden="true">{line.line.text}</span>
      <span>{line.line.text}</span>
    </p>
  </div>;
}

export function ShowtimeArrangement({ song, timeline, follow }: {
  song: Song;
  timeline: LyricTimeline;
  follow?: { current?: string; next?: string; section?: string; active: boolean; chord: string | null;
    chordRemaining: number };
}) {
  const viewport = useRef<HTMLDivElement>(null);
  const chart = useRef<HTMLDivElement>(null);
  const inset = useRef<HTMLDivElement>(null);
  const [compact, setCompact] = useState(false);
  const following = follow !== undefined;
  const sections = useMemo(() => (song.arrangement?.sections ?? []).map(section => {
    const lines = timeline.lines.filter(line => line.sectionId === section.id && line.line.text?.trim());
    const rows = chartRows(timeline, lines, following);
    const placed = new Set(rows.flatMap(row => row.chords.map(({ entry }) => entry.id)));
    return {
      section, rows,
      chords: timeline.chords.filter(chord => chord.sectionId === section.id && !placed.has(chord.id))
        .sort((a, b) => (a.start ?? Infinity) - (b.start ?? Infinity)),
    };
  }), [song, timeline, following]);
  const current = follow?.current;
  const next = follow?.next;
  const sectionId = follow?.section;
  const instrumental = following ? sections.find(group =>
    group.section.id === sectionId && !group.rows.length && group.chords.length > 0) : undefined;
  const showPair = compact || !!instrumental;

  useLayoutEffect(() => {
    const pane = viewport.current, content = chart.current;
    if (!following || instrumental || !pane || !content) return;
    const line = (id: string | undefined) => id &&
      content.querySelector<HTMLElement>('[data-line-id="' + CSS.escape(id) + '"]');
    const previous = line(current);
    const upcoming = line(next);
    const section = sectionId && content.querySelector<HTMLElement>(
      '[data-section-id="' + CSS.escape(sectionId) + '"]');
    const first = previous || upcoming || section || content.firstElementChild;
    if (!first) return;
    const reveal = (animate: boolean) => {
      const padding = 5;
      const bounds = pane.getBoundingClientRect();
      const start = first.getBoundingClientRect();
      const end = upcoming ? upcoming.getBoundingClientRect() : start;
      const top = Math.min(start.top, end.top);
      const bottom = Math.max(start.bottom, end.bottom);
      const together = !!previous && !!upcoming;
      const tooFar = together && bottom - top + 2 * padding > pane.clientHeight;
      setCompact(tooFar);
      if (tooFar) return;
      const shift = top < bounds.top + padding || bottom - top > pane.clientHeight
        ? top - bounds.top - padding : Math.max(0, bottom - bounds.bottom + padding);
      if (Math.abs(shift) < 1) return;
      pane.scrollTo({ top: pane.scrollTop + shift, behavior: animate &&
        !matchMedia("(prefers-reduced-motion: reduce)").matches ? "smooth" : "instant" });
    };
    reveal(true);
    let size = [pane.clientWidth, pane.clientHeight, content.offsetHeight].join("/");
    const observer = new ResizeObserver(() => {
      const nextSize = [pane.clientWidth, pane.clientHeight, content.offsetHeight].join("/");
      if (nextSize !== size) {
        size = nextSize;
        reveal(false);
      }
    });
    observer.observe(pane);
    observer.observe(content);
    return () => observer.disconnect();
  }, [following, current, next, sectionId, sections, instrumental]);

  const pair = showPair ? sections.flatMap(group => group.rows.filter(row =>
    (!instrumental && row.line.id === current) || row.line.id === next).map(row => ({ section: group.section, row }))) : [];
  const chordIndex = Math.max(0, instrumental?.chords.findIndex(entry => entry.id === follow?.chord) ?? 0);
  const firstChord = instrumental ? Math.min(chordIndex, Math.max(0, instrumental.chords.length - 4)) : 0;
  const instrumentalChords = instrumental?.chords.slice(firstChord, firstChord + 4);
  useLayoutEffect(() => {
    const pane = viewport.current, pairNode = inset.current;
    if (!pane || !pairNode) return;
    const fit = () => {
      pairNode.style.removeProperty("--showtime-pair-size");
      let high = parseFloat(getComputedStyle(pairNode).fontSize);
      let low = Math.min(high, 14);
      if (pairNode.offsetHeight <= pane.clientHeight) return;
      while (high - low > 0.5) {
        const size = (low + high) / 2;
        pairNode.style.setProperty("--showtime-pair-size", size + "px");
        if (pairNode.offsetHeight <= pane.clientHeight) low = size;
        else high = size;
      }
      pairNode.style.setProperty("--showtime-pair-size", low + "px");
    };
    fit();
    const observer = new ResizeObserver(fit);
    observer.observe(pane);
    return () => observer.disconnect();
  }, [showPair, current, next, instrumental, firstChord]);

  const renderRow = (row: ChartRow) => <ShowtimeChartRow key={row.line.id} row={row}
    active={follow?.active === true && row.line.id === current}
    next={row.line.id === next} activeChord={row.line.id === current ? follow?.chord ?? null : null} />;
  return <div className="showtime-arrangement">
    <div className="showtime-reading showtime-arrangement-pane" ref={viewport} role="region" tabIndex={0}
      aria-label={following ? "Live lyrics" : "Song lyrics"} inert={showPair || undefined}>
      <div className="showtime-arrangement-chart" ref={chart}>
        {!sections.length && <p>No lyrics or chords are saved for this song.</p>}
        {sections.map(({ section, rows, chords }) => <section key={section.id} data-section-id={section.id}
          className="showtime-arrangement-section">
          <h2>{section.name}</h2>
          {!rows.length && <p className="showtime-instrumental-label">Instrumental</p>}
          {!rows.length && follow?.section === section.id && follow.chord &&
            chords.some(entry => entry.id === follow.chord) && <progress aria-label="Current chord time remaining"
              value={follow.chordRemaining} />}
          {chords.length > 0 && <ChordSequence chords={chords} timeline={timeline}
            activeChord={follow?.chord} showUntimed={following} />}
          {rows.map(renderRow)}
        </section>)}
      </div>
    </div>
    {showPair && <div className="showtime-reading showtime-arrangement-pair" role="region" tabIndex={0}
      aria-label="Live lyrics">
      <div ref={inset}>
        {instrumental && instrumentalChords && <section className="showtime-arrangement-section">
          <h2>{instrumental.section.name}</h2>
          <ChordSequence timeline={timeline} chords={instrumentalChords} activeChord={follow?.chord} showUntimed />
          <progress aria-label="Current chord time remaining" value={follow?.chordRemaining ?? 0} />
        </section>}
        {pair.map(({ section, row }) => <section key={row.line.id} className="showtime-arrangement-section">
          <h2>{section.name}</h2>
          {renderRow(row)}
        </section>)}
      </div>
    </div>}
  </div>;
}
