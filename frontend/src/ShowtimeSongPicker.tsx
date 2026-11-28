import { FileAudio, Headphones, Play, Search, Star, Text } from "lucide-react";
import type { AudioAvailability, ShowtimeMode, SongListing } from "./showtime-client";
import { useSongFavourites } from "./song-favourites";

const audioDescriptions: Record<AudioAvailability, string> = {
  none: "No reference audio",
  reference: "Reference audio",
  reference_and_stems: "Reference audio and stems",
};

export type SongSelection = { query: string; sort: "title" | "artist"; id: string };
export function ShowtimeSongPicker({ songs, selection, onChange, onPrepare, onLyrics, blocked, preparing, compact, allowSort, catalogFailed, allowFavourites }: {
  songs: SongListing[] | null;
  selection: SongSelection;
  onChange: (selection: SongSelection) => void;
  onPrepare: (mode: ShowtimeMode, id: string) => void;
  onLyrics: (id: string) => void;
  blocked: boolean;
  preparing: boolean;
  compact: boolean;
  allowSort: boolean;
  catalogFailed: boolean;
  allowFavourites: boolean;
}) {
  const favourites = useSongFavourites("xr-showtime-favourites-v1");
  const words = selection.query.toLocaleLowerCase().trim().split(/\s+/);
  const visible = (songs ?? []).filter(song => {
    const name = (song.title + " " + (song.artist || "")).toLocaleLowerCase();
    return words.every(word => name.includes(word));
  }).sort((a, b) => {
    const artist = allowSort && selection.sort === "artist" ? (a.artist || "").localeCompare(b.artist || "") : 0;
    const pinned = allowFavourites ? favourites.pinnedOrder(a.id, b.id) : 0;
    return pinned || artist || a.title.localeCompare(b.title) || a.id.localeCompare(b.id);
  });
  const selected = visible.find(song => song.id === selection.id);
  const prepare = (mode: ShowtimeMode) => {
    if (selected && !blocked) onPrepare(mode, selected.id);
  };

  return <section className="showtime-picker" aria-label={compact ? "Song picker" : undefined}
    aria-labelledby={compact ? undefined : "showtime-saved-songs"}>
    <div className="showtime-picker-toolbar">
      {!compact && <h2 id="showtime-saved-songs">Saved songs</h2>}
      <div className="showtime-picker-tools">
        <label className="showtime-picker-search">
          <Search size={18} aria-hidden="true" />
          <input type="search" aria-label="Find a song or artist" placeholder="Find a song or artist…"
            value={selection.query} onChange={event => onChange({ ...selection, query: event.target.value })} />
        </label>
        {allowSort && <label>Sort by
          <select aria-label="Sort by" value={selection.sort} onChange={event => onChange({
            ...selection, sort: event.target.value === "artist" ? "artist" : "title",
          })}>
            <option value="title">Title</option>
            <option value="artist">Artist</option>
          </select>
        </label>}
      </div>
    </div>
    <div className="showtime-picker-list">
      {!compact && <div className="showtime-picker-column" aria-hidden="true">Song</div>}
      <div role="radiogroup" aria-label={compact ? "Songs" : "Saved songs"}>
        {visible.map(song => {
          const favourite = allowFavourites && favourites.ids.has(song.id);
          return <label className="showtime-picker-song" key={song.id}
            {...(allowFavourites ? favourites.rowActions(song.id) : {})}>
            <input type="radio" name="showtime-song" checked={selection.id === song.id}
              aria-label={[song.title, song.artist].filter(Boolean).join(" · ")}
              aria-describedby={"showtime-audio-" + song.id}
              aria-keyshortcuts={allowFavourites ? "Shift+F10" : undefined}
              onChange={() => onChange({ ...selection, id: song.id })} />
            <FileAudio size={18} aria-hidden="true" data-audio={song.audio_availability} />
            <span hidden id={"showtime-audio-" + song.id}>{(song.audio_availability &&
              audioDescriptions[song.audio_availability]) || "Audio availability unknown"}{favourite && ". Favourite"}</span>
            <span><strong>{song.title}</strong>{song.artist && <small>{song.artist}</small>}</span>
            {favourite && <Star className="showtime-favourite" size={16} fill="currentColor" aria-hidden="true" />}
          </label>;
        })}
      </div>
      {compact && !songs && <p className="showtime-picker-empty" role="status">
        {catalogFailed ? "Could not load songs. Retrying…" : "Loading songs…"}
      </p>}
      {songs && !visible.length && <p className="showtime-picker-empty" role="status">
        {songs.length ? "No songs match your search." : "No saved songs."}
      </p>}
    </div>
    <div className="showtime-picker-footer">
      {preparing ? <span role="status">Preparing playback…</span> : !compact && (
        selected ? <div><strong>{selected.title}</strong>{selected.artist && <small>{selected.artist}</small>}</div> :
          <span>Select a song</span>)}
      <div className="showtime-picker-buttons">
        <button type="button" className="primary" disabled={blocked || !selected} onClick={() => prepare("band")}>
          <Play size={17} aria-hidden="true" /> Live band
        </button>
        <button type="button" disabled={blocked || !selected} onClick={() => prepare("reference")}>
          <Headphones size={17} aria-hidden="true" /> Backing Track
        </button>
        <button type="button" disabled={!selected} onClick={() => selected && onLyrics(selected.id)}>
          <Text size={17} aria-hidden="true" /> Lyrics
        </button>
      </div>
    </div>
  </section>;
}
