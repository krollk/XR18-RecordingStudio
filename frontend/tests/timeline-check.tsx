// Local integration harness: production UI and real timing backend, disposable song.
import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { TimingRepair } from "../src/TimingRepair";
import { api } from "../src/api";
import { Modal } from "../src/Modal";
import { sectionTimingWarnings } from "../src/section-timing-warnings";
import type { SongLibrary } from "../src/song-types";
import type { ChordPattern } from "../src/timing-timeline";
import "../src/tokens.css";
import "../src/style.css";
import "../src/songs.css";
import "../src/ux.css";
function Harness() {
  const [library, setLibrary] = useState<SongLibrary | null>(null);
  const [open, setOpen] = useState(true);
  const [copied, setCopied] = useState<ChordPattern | null>(null);
  useEffect(() => {
    void api<SongLibrary>("songs", { action: "read" }).then(setLibrary);
  }, []);
  if (!library) return <p>Loading fixture</p>;
  return (
    <main style={{ maxWidth: 1100, margin: "auto", padding: 12 }}>
      <h1>Waveform review integration fixture</h1>
      <p role="status">Sections needing review: {sectionTimingWarnings(library.songs[0]).size}</p>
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
      {open && <Modal title="Timeline fixture" onClose={() => setOpen(false)}><TimingRepair
        song={library.songs[0]}
        library={library}
        onSaved={setLibrary}
        disabled={false}
        clipboard={{ pattern: copied, onCopy: setCopied }}
        sectionScope={{ sectionId: "verse", combinedIds: ["intro", "verse"] }}
      /></Modal>}
    </main>
  );
}
createRoot(document.getElementById("root")!).render(<Harness />);
