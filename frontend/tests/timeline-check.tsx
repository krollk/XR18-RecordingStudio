// Local integration harness: production UI and real timing backend, disposable song.
import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { TimingRepair } from "../src/TimingRepair";
import { api } from "../src/api";
import type { SongLibrary } from "../src/song-types";
import "../src/tokens.css";
import "../src/style.css";
import "../src/songs.css";
function Harness() {
  const [library, setLibrary] = useState<SongLibrary | null>(null);
  useEffect(() => {
    void api<SongLibrary>("songs", { action: "read" }).then(setLibrary);
  }, []);
  if (!library) return <p>Loading fixture</p>;
  return (
    <main style={{ maxWidth: 1100, margin: "auto", padding: 12 }}>
      <h1>Waveform review integration fixture</h1>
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
      <TimingRepair
        song={library.songs[0]}
        library={library}
        onSaved={setLibrary}
        disabled={false}
        sectionScope={{ sectionId: "verse", combinedIds: ["intro", "verse"] }}
      />
    </main>
  );
}
createRoot(document.getElementById("root")!).render(<Harness />);
