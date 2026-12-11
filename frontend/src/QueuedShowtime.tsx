import type { ReactNode } from "react";
import { Play } from "lucide-react";
import { TransportIconButton } from "./PlaybackButtons";
import { Showtime } from "./Showtime";
import type { SongClockFeed } from "./song-clock";
import type { Song } from "./song-types";
import type { LiveChart, SongListing } from "./showtime-client";

// Return the stage itself so React keeps its DOM and fullscreen session when the run starts.
export function renderQueuedShowtime({ songId, mode, listing, chart, status, leadInBars, phone, embedded, feed, controller,
  onPlay, onClear, onRetry, onExit, headerActions }: {
  songId: string; mode: "band" | "reference"; listing?: SongListing; chart: LiveChart | null; status: string;
  leadInBars?: number; phone: boolean; embedded: boolean; feed: Pick<SongClockFeed, "read">; controller: boolean;
  onPlay?: () => void; onClear?: () => void; onRetry?: () => void; onExit: () => void; headerActions?: ReactNode;
}) {
  const loadingSong: Song = { id: songId, title: listing?.title ?? "Showtime", artist: listing?.artist ?? "",
    bpm: listing?.bpm ?? null, meter: listing?.meter ?? null, key: null, pulse: "written", recording: "",
    arrangement: null };
  return <Showtime key={songId} song={chart?.song ?? loadingSong} openingPending={!chart} leadInBars={leadInBars}
    queueStatus={status} timingStatus={mode === "reference" ? "Backing Track" : "Live band"}
    reference={mode === "reference" ? chart?.reference ?? null : undefined}
    phone={phone} feed={feed} bypassSectionBpm={false} completed={false} connectionError={false}
    allowFullscreen={!embedded} onExit={onExit} headerActions={headerActions}
    tabletControls={() => <div className="stage-controls" role="group" aria-label="Stage controls">
      {controller && <div className="playback-buttons" role="group" aria-label="Playback">
        <TransportIconButton icon={Play} label="Play" action={onPlay} primary />
        <button type="button" disabled={!onClear} onClick={onClear}>Change song</button>
      </div>}
      {onRetry && <button type="button" onClick={onRetry}>Retry chart</button>}
    </div>} />;
}
