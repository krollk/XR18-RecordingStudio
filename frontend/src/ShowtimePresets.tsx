import { useState } from "react";
import { api } from "./api";

type Mode = "band" | "reference";
type Preset = {
  count_in: string; route: string;
  click: boolean; voice: boolean; reference: boolean;
  click_volume: number; voice_volume: number; reference_volume: number;
};

export function ShowtimePresets() {
  const [mode, setMode] = useState<Mode>("band");
  const [presets, setPresets] = useState<Record<Mode, Preset> | null>(null);
  const [message, setMessage] = useState("");
  const [busy, setBusy] = useState(false);
  const preset = presets?.[mode];
  async function load() {
    setBusy(true);
    try { setPresets(await api("showtime/v1/presets")); setMessage(""); }
    catch (error) { setMessage(String(error)); }
    finally { setBusy(false); }
  }
  async function save() {
    setBusy(true);
    try {
      const saved = await api<Preset>("showtime/v1/presets", { mode, options: preset });
      setPresets(previous => previous && { ...previous, [mode]: saved });
      setMessage("Defaults saved");
    } catch (error) { setMessage(String(error)); }
    finally { setBusy(false); }
  }
  function change(patch: Partial<Preset>) {
    setPresets(previous => previous && { ...previous, [mode]: { ...previous[mode], ...patch } });
    setMessage("");
  }
  return <details onToggle={event => { if (event.currentTarget.open && !presets && !busy) void load(); }}>
    <summary>Mobile Showtime defaults</summary>
    <div className="actions">
      <label>Playback <select value={mode} disabled={busy} onChange={event => setMode(event.target.value as Mode)}>
        <option value="band">Live band</option><option value="reference">Reference</option>
      </select></label>
      {preset && <>
        <label>Count-in <select value={preset.count_in} disabled={busy} onChange={event => change({ count_in: event.target.value })}>
          <option value="off">Off</option>{[1, 2, 4].map(count => <option key={count}>{count}</option>)}
        </select></label>
        <label>Output <select value={preset.route} disabled={busy} onChange={event => change({ route: event.target.value })}>
          <option value="mono">Mono</option><option value="left">Left only</option><option value="right">Right only</option>
        </select></label>
        {(mode === "band" ? ["click", "voice"] as const : ["reference", "click", "voice"] as const).map(source => {
          const level: `${typeof source}_volume` = `${source}_volume`;
          return <label key={source}>
            <input type="checkbox" checked={preset[source]} disabled={busy} onChange={event => change({ [source]: event.target.checked })} />
            {source}
            <input aria-label={source + " level"} type="range" min={0} max={1} step={.05} value={preset[level]}
              disabled={busy || !preset[source]} onChange={event => change({ [level]: Number(event.target.value) })} />
          </label>;
        })}
        <button disabled={busy} onClick={() => void save()}>Save defaults</button>
      </>}
      {message && <p role="status">{message}</p>}
    </div>
  </details>;
}
