import { useEffect, useRef, useState, type ReactNode } from "react";
import { Ellipsis, Pause, Play, SkipBack, SkipForward, SlidersHorizontal, Square } from "lucide-react";
import { Modal } from "./Modal";
import { stemLabel, stemNames, type StemMix } from "./stem-mix";

type Action = () => void;
type Mix = Required<StemMix>;

export function StageControls({ transport, mix, levels, more, browse, message, disabled = false }: {
  transport?: { previous?: Action; next?: Action; playPause?: Action; playing: boolean; stop: Action };
  mix?: { value: Mix; change: (value: Mix) => void; remote?: boolean };
  levels?: { values: Record<string, number>; change: (name: string, value: number) => void; remote?: boolean };
  more: ReactNode;
  browse: { label: string; toggle: Action };
  message?: ReactNode;
  disabled?: boolean;
}) {
  const [dialog, setDialog] = useState<"mix" | "more" | null>(null);
  const current = mix?.value;
  const enabled = current && stemNames.filter(name => current.stems[name].enabled).length;
  const hasMix = Boolean(mix || levels);
  const close = () => setDialog(null);
  return <>
    {!dialog && message}
    <div className={`stage-controls${mix ? " has-stems" : ""}`} aria-label="Stage controls" role="group">
      {transport && <div className="stage-transport" role="group" aria-label="Playback">
        <button type="button" aria-label="Previous section" title="Previous section" disabled={disabled || !transport.previous}
          onClick={transport.previous}><SkipBack aria-hidden="true" /></button>
        {transport.playPause && <button type="button" aria-label={transport.playing ? "Pause" : "Play"}
          title={transport.playing ? "Pause" : "Play"} disabled={disabled} onClick={transport.playPause}>
          {transport.playing ? <Pause aria-hidden="true" /> : <Play aria-hidden="true" />}
        </button>}
        <button type="button" aria-label="Stop" title="Stop" disabled={disabled} onClick={transport.stop}>
          <Square aria-hidden="true" />
        </button>
        <button type="button" aria-label="Next section" title="Next section" disabled={disabled || !transport.next}
          onClick={transport.next}><SkipForward aria-hidden="true" /></button>
      </div>}
      {mix && current && <div className="stage-stems" role="group" aria-label="Stems">
        {stemNames.map(name => <button type="button" key={name} aria-pressed={current.stems[name].enabled}
          disabled={disabled || (enabled === 1 && current.stems[name].enabled)}
          title={enabled === 1 && current.stems[name].enabled ? "Keep one stem enabled" : undefined}
          onClick={() => mix.change({ reference_source: "stems", stems: { ...current.stems,
            [name]: { ...current.stems[name], enabled: !current.stems[name].enabled } } })}>
          {stemLabel(name)}
        </button>)}
      </div>}
      <div className="stage-actions">
        {hasMix && <button type="button" aria-haspopup="dialog" aria-label="Mix" title="Mix"
          onClick={event => { event.currentTarget.focus(); setDialog("mix"); }}>
          <SlidersHorizontal aria-hidden="true" /><span>Mix</span>
        </button>}
        <button type="button" aria-haspopup="dialog" aria-label="More" title="More"
          onClick={event => { event.currentTarget.focus(); setDialog("more"); }}>
          <Ellipsis aria-hidden="true" /><span>More</span>
        </button>
      </div>
    </div>
    {dialog === "mix" && hasMix && <Modal title="Mix" className="stage-dialog" onClose={close}>
      {message}
      <fieldset className="stage-settings" aria-label="Mix settings" aria-disabled={disabled}>
        {mix && current && <>
          <label className="stage-source">Source
            <select aria-label="Reference source" value={current.reference_source}
              onChange={event => {
                if (!disabled) mix.change({ ...current, reference_source: event.target.value as Mix["reference_source"] });
              }}>
              <option value="master">Master</option><option value="stems">Stems</option>
            </select>
          </label>
          {current.reference_source === "stems" && stemNames.map(name => <StageLevel key={name}
            label={stemLabel(name)} accessibleLabel={`${name} stem volume`} value={current.stems[name].volume}
            remote={mix.remote} disabled={!current.stems[name].enabled} blocked={disabled}
            change={volume => mix.change({ ...current, stems: { ...current.stems,
              [name]: { ...current.stems[name], volume } } })} />)}
        </>}
        {levels && Object.entries(levels.values).map(([name, value]) => <StageLevel key={name}
          label={name[0].toUpperCase() + name.slice(1)} accessibleLabel={name + " level"} value={value}
          remote={levels.remote} blocked={disabled} change={level => levels.change(name, level)} />)}
      </fieldset>
    </Modal>}
    {dialog === "more" && <Modal title="More" className="stage-dialog" onClose={close}>
      {message}
      <div className="stage-settings">
        <button type="button" onClick={() => { close(); browse.toggle(); }}>{browse.label}</button>
        {more}
      </div>
    </Modal>}
  </>;
}

function StageLevel({ label, accessibleLabel, value, change, remote, disabled, blocked }: {
  label: string; accessibleLabel: string; value: number; change: (value: number) => void;
  remote?: boolean; disabled?: boolean; blocked: boolean;
}) {
  const input = useRef<HTMLInputElement>(null);
  const latest = useRef({ change, blocked });
  latest.current = { change, blocked };
  const [draft, setDraft] = useState<number | null>(null);
  useEffect(() => {
    if (!remote) return;
    const slider = input.current!;
    // The native change event commits once at the end of a drag or key adjustment.
    const commit = () => {
      if (!latest.current.blocked) latest.current.change(slider.valueAsNumber);
      setDraft(null);
    };
    slider.addEventListener("change", commit);
    return () => slider.removeEventListener("change", commit);
  }, [remote]);
  const shown = draft ?? value;
  return <label className="stage-level">
    <span>{label}</span>
    <input ref={input} aria-label={accessibleLabel} type="range" min={0} max={1} step={.01}
      value={shown} disabled={disabled}
      onChange={event => {
        if (blocked) return;
        if (remote) setDraft(event.currentTarget.valueAsNumber);
        else change(event.currentTarget.valueAsNumber);
      }} />
    <output>{Math.round(shown * 100)}%</output>
  </label>;
}
