import { FileAudio, Headphones, Play, Search } from "lucide-react";
import type { SongListing } from "./showtime-client";

export type SongSelection = { query: string; sort: "title" | "artist"; id: string };
export type ShowtimeMode = "band" | "reference";

export function ShowtimeSongPicker({ songs, selection, onChange, onPlay, blocked, preparing }: {
  songs: SongListing[] | null;
  selection: SongSelection;
  onChange: (selection: SongSelection) => void;
  onPlay: (mode: ShowtimeMode, id: string) => void;
  blocked: boolean;
  preparing: boolean;
}) {
  const words = selection.query.toLocaleLowerCase().trim().split(/\s+/);
  const visible = (songs ?? []).filter(song => {
    const name = (song.title + " " + (song.artist || "")).toLocaleLowerCase();
    return words.every(word => name.includes(word));
  }).sort((a, b) => {
    const artist = selection.sort === "artist" ? (a.artist || "").localeCompare(b.artist || "") : 0;
    return artist || a.title.localeCompare(b.title) || a.id.localeCompare(b.id);
  });
  const selected = visible.find(song => song.id === selection.id);
  const play = (mode: ShowtimeMode) => {
    if (selected && !blocked) onPlay(mode, selected.id);
  };

  return <section className="showtime-picker" aria-labelledby="showtime-saved-songs">
    <div className="showtime-picker-toolbar">
      <div className="showtime-picker-heading">
        <h2 id="showtime-saved-songs">Saved songs</h2>
        {songs && <span>{songs.length} saved</span>}
      </div>
      <div className="showtime-picker-tools">
        <label className="showtime-picker-search">
          <Search size={18} aria-hidden="true" />
          <input type="search" aria-label="Find a song or artist" placeholder="Find a song or artist…"
            value={selection.query} onChange={event => onChange({ ...selection, query: event.target.value })} />
        </label>
        <label className="showtime-picker-sort">
          <span>Sort by</span>
          <select value={selection.sort} onChange={event => onChange({
            ...selection, sort: event.target.value === "artist" ? "artist" : "title",
          })}>
            <option value="title">Title</option>
            <option value="artist">Artist</option>
          </select>
        </label>
      </div>
    </div>
    <div className="showtime-picker-list">
      <div className="showtime-picker-row showtime-picker-column" aria-hidden="true">Song</div>
      <div role="radiogroup" aria-label="Saved songs">
        {visible.map(song => <label className="showtime-picker-row showtime-picker-song" key={song.id}>
          <input type="radio" name="showtime-song" checked={selection.id === song.id}
            aria-label={[song.title, song.artist].filter(Boolean).join(" · ")}
            onChange={() => onChange({ ...selection, id: song.id })} />
          <span className="showtime-picker-name">
            <FileAudio size={18} aria-hidden="true" />
            <span><strong>{song.title}</strong>{song.artist && <span>{song.artist}</span>}</span>
          </span>
        </label>)}
      </div>
      {songs && !visible.length && <p className="showtime-picker-empty" role="status">
        {songs.length ? "No songs match your search." : "No saved songs."}
      </p>}
    </div>
    <div className="showtime-picker-footer">
      {preparing ? <span role="status">Preparing playback…</span> :
        selected ? <div><strong>{selected.title}</strong>{selected.artist && <span>{selected.artist}</span>}</div> :
          <span>Select a song</span>}
      <div className="showtime-picker-buttons">
        <button type="button" className="primary" disabled={blocked || !selected} onClick={() => play("band")}>
          <Play size={17} aria-hidden="true" /> Live band
        </button>
        <button type="button" disabled={blocked || !selected} onClick={() => play("reference")}>
          <Headphones size={17} aria-hidden="true" /> Backing Track
        </button>
      </div>
    </div>
  </section>;
}
