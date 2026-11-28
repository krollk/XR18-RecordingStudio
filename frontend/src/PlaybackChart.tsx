import { Fragment, memo, useLayoutEffect, useMemo, useRef } from "react";
import {
  sectionLyricChart,
  type ChordEntry,
  type LyricChartRow,
  type LyricTimeline,
} from "./lyric-timeline";
import type { SongSection } from "./song-types";
import "./playback-chart.css";

type Anchor = {
  entry: ChordEntry;
  kind: "word" | "before" | "line";
  word: number;
  fraction?: number;
};

function chartLine(row: LyricChartRow) {
  const anchors: Anchor[] = row.before.map(entry => ({ entry, kind: "before", word: 0 }));
  row.words.forEach((word, index) => {
    for (const entry of word.before) anchors.push({ entry, kind: "before", word: index });
    for (const entry of word.chords) anchors.push({ entry, kind: "word", word: index });
  });
  for (const { entry, fraction } of row.changes) anchors.push({ entry, kind: "line", word: 0, fraction });
  const words = row.words.length ? row.words : Array.from(
    (row.line.line.text || "").matchAll(/(\s*)(\S+)/gu),
    match => ({ space: match[1], text: match[2] }),
  );
  return { line: row.line, words, anchors };
}

function buildSheet(timeline: LyricTimeline, arrangement?: SongSection[]) {
  const sections = arrangement ?? timeline.sections.map(span => span.section);
  const spans = new Map(timeline.sections.map(span => [span.section.id, span]));
  const sheet = sections.map(section => {
    const { rows, tail } = sectionLyricChart(timeline, section.id);
    return {
      section, span: spans.get(section.id),
      lines: rows.filter(row => row.line.line.text?.trim()).map(chartLine),
      tail,
    };
  });

  // A pickup can be charted by both bordering sections. Prefer its sung word
  // to a held chord on a line-only chart, then give that event one label.
  const placements = new Map<string, { anchor: Anchor; priority: number }>();
  for (const { section, lines } of sheet) {
    for (const row of lines) {
      for (const anchor of row.anchors) {
        const insideWords = anchor.kind === "word" || (anchor.kind === "before" && anchor.word > 0);
        const startsOnLine = anchor.kind === "line" && anchor.entry.start !== null &&
          row.line.start !== null && anchor.entry.start >= row.line.start;
        const priority = (insideWords ? 4 : startsOnLine ? 2 : 0) + Number(anchor.entry.sectionId === section.id);
        if (priority > (placements.get(anchor.entry.id)?.priority ?? -1))
          placements.set(anchor.entry.id, { anchor, priority });
      }
    }
  }
  for (const group of sheet) {
    for (const row of group.lines)
      row.anchors = row.anchors.filter(anchor => placements.get(anchor.entry.id)?.anchor === anchor);
    group.tail = group.tail.filter(entry => !placements.has(entry.id));
    const tailIds = new Set(group.tail.map(entry => entry.id));
    // Keep changes in rests, instrumental passages, and untimed charts.
    const remaining = timeline.chords
      .filter(entry => entry.sectionId === group.section.id && !placements.has(entry.id) && !tailIds.has(entry.id))
      .sort((a, b) => (a.start ?? Infinity) - (b.start ?? Infinity));
    for (const entry of remaining) {
      const start = entry.start;
      const next = start === null ? undefined :
        group.lines.find(row => row.line.start !== null && start < row.line.start);
      if (next) next.anchors.push({ entry, kind: "before", word: 0 });
      else group.tail.push(entry);
    }
    for (const row of group.lines)
      row.anchors.sort((a, b) => (a.entry.start ?? Infinity) - (b.entry.start ?? Infinity));
    group.tail.sort((a, b) => (a.start ?? Infinity) - (b.start ?? Infinity));
  }
  return sheet;
}

type ChartLine = ReturnType<typeof chartLine>;

function ChordLabel({ entry, anchor, active }: { entry: ChordEntry; anchor?: Anchor; active: boolean }) {
  const detail = [
    entry.start === null ? "Chord timing unavailable" : entry.chord.timing_basis === "estimated" ? "Estimated timing" : "Chart timing",
    anchor?.kind === "line" && "Position estimated within this lyric line",
    entry.chord.timing_review?.status === "unresolved" && "Timing needs review",
  ].filter(Boolean).join(" · ");
  return (
    <span className="playback-chord" aria-current={active || undefined} title={detail}
      data-chord-id={entry.id} data-anchor={anchor?.kind ?? "tail"} data-word={anchor?.word} data-fraction={anchor?.fraction}>
      {entry.chord.chord}{entry.start === null && <small>Untimed</small>}
    </span>
  );
}

const ScoreLine = memo(function ScoreLine({ row, active, past, activeChord }: {
  row: ChartLine; active: boolean; past: boolean; activeChord: string | null;
}) {
  return (
    <p className="playback-line" data-line-id={row.line.id} data-past={past || undefined} aria-current={active || undefined}>
      {row.words.map((word, i) => (
        <Fragment key={i}>{word.space}<span className="playback-word">{word.text}</span></Fragment>
      ))}
      {row.anchors.map(anchor => (
        <ChordLabel key={anchor.entry.id} entry={anchor.entry} anchor={anchor} active={anchor.entry.id === activeChord}/>
      ))}
    </p>
  );
});

// Measure the words at their natural wrapping width. Only visual lines with
// chords receive extra height. Measuring and writing in batches avoids a
// browser layout for each word or chord in a long arrangement.
function layOutChords(pane: HTMLElement) {
  const rows = Array.from(pane.querySelectorAll<HTMLElement>(".playback-line:has(.playback-chord)"));
  for (const word of pane.querySelectorAll<HTMLElement>(".playback-word[style]"))
    word.style.removeProperty("--chord-space");
  const lifts: { word: HTMLElement; height: number }[] = [];
  const labels: { label: HTMLElement; word: HTMLElement; left: number; offset: number }[] = [];
  for (const row of rows) {
    const words = Array.from(row.querySelectorAll<HTMLElement>(".playback-word"), word => ({
      word, left: word.offsetLeft, top: word.offsetTop, width: word.offsetWidth,
    }));
    const totalWidth = words.reduce((sum, word) => sum + word.width, 0);
    const groups = new Map<number, { label: HTMLElement; word: HTMLElement; left: number; width: number }[]>();
    const chordLabels = row.querySelectorAll<HTMLElement>(".playback-chord");
    const pitch = chordLabels[0].offsetHeight + 2;
    for (const label of chordLabels) {
      let index = Number(label.dataset.word);
      let inset = 0;
      if (label.dataset.anchor === "line") {
        inset = Number(label.dataset.fraction) * totalWidth;
        while (index < words.length - 1 && inset > words[index].width) inset -= words[index++].width;
      }
      const word = words[index];
      const width = label.offsetWidth;
      let left = word.left + inset;
      const previous = words[index - 1];
      if (label.dataset.anchor === "before" && previous?.top === word.top)
        left = (previous.left + previous.width + word.left - width) / 2;
      left = Math.max(0, Math.min(left, row.clientWidth - width));
      let group = groups.get(word.top);
      if (!group) groups.set(word.top, group = []);
      group.push({ label, word: word.word, left, width });
    }
    for (const [top, group] of groups) {
      const rightEdges: number[] = [];
      for (const item of group.sort((a, b) => a.left - b.left)) {
        let lane = rightEdges.findIndex(end => end + 3 <= item.left);
        if (lane === -1) lane = rightEdges.length;
        rightEdges[lane] = item.left + item.width;
        labels.push({ ...item, offset: lane * pitch });
      }
      for (const word of words)
        if (word.top === top) lifts.push({ word: word.word, height: rightEdges.length * pitch });
    }
  }
  for (const { word, height } of lifts) word.style.setProperty("--chord-space", height + "px");
  const tops = labels.map(label => label.word.offsetTop + label.offset);
  labels.forEach(({ label, left }, i) => {
    label.style.left = left + "px";
    label.style.top = tops[i] + "px";
  });
}

export function PlaybackChart({ timeline, sections, sectionId, activeLine, cueLineId, activeChord, chordRemaining, following, onBrowse, showSectionStart }: {
  timeline: LyricTimeline;
  sections?: SongSection[];
  sectionId: string | null;
  activeLine: string | null;
  cueLineId?: string | null;
  activeChord: string | null;
  chordRemaining: number;
  following: boolean;
  showSectionStart?: boolean;
  onBrowse: () => void;
}) {
  const sheet = useMemo(() => buildSheet(timeline, sections), [timeline, sections]);
  const lines = useMemo(() => sheet.flatMap(group => group.lines), [sheet]);
  const pane = useRef<HTMLElement>(null);
  const duration = useRef<HTMLProgressElement>(null);
  const expectedScroll = useRef(0);
  const group = sheet.find(item => item.section.id === sectionId);
  const cueIndex = group?.lines.findIndex(row => row.line.id === cueLineId) ?? -1;
  const target = showSectionStart ? undefined : activeLine ?? (group?.lines.find((row, i) => i > cueIndex && row.line.start !== null)
    ?? group?.lines[Math.max(0, cueIndex)])?.line.id;
  const pivot = lines.findIndex(row => row.line.id === target);
  const instrumentalChord = !group?.lines.length ? activeChord : null;
  const follow = useRef(() => {});
  useLayoutEffect(() => {
    const viewport = pane.current!;
    follow.current = () => {
      if (!following || !sectionId) return;
      const findLine = (id?: string) => id ? viewport.querySelector<HTMLElement>(`[data-line-id="${CSS.escape(id)}"]`) : null;
      const heading = viewport.querySelector<HTMLElement>(`[data-section-id="${CSS.escape(sectionId)}"]`);
      const row = findLine(target);
      const previous = findLine(lines[pivot - 1]?.line.id);
      let anchor = row ?? heading;
      if (row && previous && row.offsetTop + row.offsetHeight - previous.offsetTop <= viewport.clientHeight * .75)
        anchor = previous;
      else if (row && target === group?.lines[0]?.line.id && heading && row.offsetTop - heading.offsetTop < viewport.clientHeight / 4)
        anchor = heading;
      if (instrumentalChord && heading) {
        const chord = viewport.querySelector<HTMLElement>(`[data-chord-id="${CSS.escape(instrumentalChord)}"]`);
        if (chord && chord.offsetTop + chord.offsetHeight - heading.offsetTop > viewport.clientHeight * .75)
          anchor = chord;
      }
      if (anchor) {
        viewport.scrollTop = anchor.offsetTop;
        expectedScroll.current = viewport.scrollTop;
      }
    };
    follow.current();
  }, [following, sectionId, group, lines, target, pivot, instrumentalChord]);

  useLayoutEffect(() => {
    const viewport = pane.current!;
    function measure() {
      layOutChords(viewport);
      follow.current();
    }
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(viewport);
    let mounted = true;
    void document.fonts.ready.then(() => { if (mounted) measure(); });
    return () => { mounted = false; observer.disconnect(); };
  }, [sheet]);

  // The instrumental countdown changes between beats. It is the only part
  // of the sheet to update at that frequency.
  useLayoutEffect(() => {
    if (duration.current) duration.current.value = chordRemaining;
  }, [sheet, sectionId, chordRemaining]);

  const contents = useMemo(() => {
    let index = -1;
    const currentGroup = sheet.findIndex(item => item.section.id === sectionId);
    return sheet.map(({ section, span, lines: rows, tail }, groupIndex) => (
      <Fragment key={section.id}>
        <h2 className="playback-section-label" data-section-id={section.id}>
          {section.name}{span && <small>Bars {span.start + 1}–{span.end}</small>}
        </h2>
        {rows.map(row => {
          index++;
          return <ScoreLine key={row.line.id} row={row} active={row.line.id === activeLine}
            past={groupIndex < currentGroup || index < pivot || (row.line.id === cueLineId && !activeLine)}
            activeChord={row.anchors.some(a => a.entry.id === activeChord) ? activeChord : null}/>
        })}
        {!rows.length && !tail.length && <p className="playback-instrumental">Instrumental / no lyrics</p>}
        {tail.length > 0 && (
          <div className="playback-tail" role="group" aria-label={rows.length ? "Additional chord changes" : "Instrumental progression"}>
            {tail.map(entry => <ChordLabel key={entry.id} entry={entry} active={entry.id === activeChord}/>)}
          </div>
        )}
        {!rows.length && section.id === sectionId && tail.some(entry => entry.start !== null) && (
          <progress ref={duration} className="playback-chord-duration" aria-label="Current chord time remaining" max={1} value={0}/>
        )}
      </Fragment>
    ));
  }, [sheet, sectionId, activeLine, pivot, cueLineId, activeChord]);

  const browse = () => { if (following) onBrowse(); };
  return (
    <main className="showtime-reading playback-chart" aria-label="Playback chart" ref={pane} tabIndex={0}
      onWheel={event => { if (event.deltaY) browse(); }} onTouchMove={browse}
      onScroll={event => { if (Math.abs(event.currentTarget.scrollTop - expectedScroll.current) > 1) browse(); }}
      onKeyDown={event => {
        const view = event.currentTarget;
        const page = view.clientHeight * .9;
        const distances: Record<string, number> = {
          ArrowDown: 40, ArrowUp: -40, PageDown: page, PageUp: -page,
          Home: -view.scrollHeight, End: view.scrollHeight, " ": event.shiftKey ? -page : page,
        };
        if (!Object.hasOwn(distances, event.key)) return;
        event.preventDefault();
        browse();
        view.scrollTop += distances[event.key];
      }}>
      {contents}
      {!sheet.length && <p className="playback-instrumental">No chart available</p>}
      <div className="playback-end-space" aria-hidden="true"/>
    </main>
  );
}
