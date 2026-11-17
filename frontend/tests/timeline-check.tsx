// Local integration harness: production UI and real timing backend, disposable song.
import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { TimingRepair } from "../src/TimingRepair";
import { api } from "../src/api";
import { TimelineDialog } from "../src/TimelineDialog";
import { sectionTimingWarnings } from "../src/section-timing-warnings";
import type { SongLibrary } from "../src/song-types";
import "../src/tokens.css";
import "../src/style.css";
import "../src/songs.css";
import "../src/ux.css";
function Harness() {
  const [library, setLibrary] = useState<SongLibrary | null>(null);
  const [open, setOpen] = useState(true);
  const songIndex = new URLSearchParams(location.search).get("song") === "2" ? 1 : 0;
  useEffect(() => {
    void api<SongLibrary>("songs", { action: "read" }).then(setLibrary);
  }, []);
  if (!library) return <p>Loading fixture</p>;
  const song = library.songs[songIndex];
  return (
    <main style={{ maxWidth: 1100, margin: "auto", padding: 12 }}>
      <h1>Waveform review fixture: {song.title}</h1>
      <p role="status">Sections needing review: {sectionTimingWarnings(song).size}</p>
      <button onClick={() => setOpen(true)}>Open timeline</button>
      <button
        onClick={() =>
          api<SongLibrary>("songs", {
            action: "undo",
            revision: library.revision,
          }).then(setLibrary)
        }
      >
        Undo saved review
      </button>
      {open && <TimelineDialog title="Timeline fixture" onClose={() => setOpen(false)}><TimingRepair
        song={song}
        library={library}
        onSaved={setLibrary}
        disabled={false}
        sectionScope={{ sectionId: "verse", combinedIds: ["intro", "verse"] }}
      /></TimelineDialog>}
    </main>
  );
}
createRoot(document.getElementById("root")!).render(
  new URLSearchParams(location.search).has("text")
    ? <textarea aria-label="Clipboard text fixture" />
    : <Harness />,
);
