import { cleanStemMix, stemNames, type StemMix } from "./stem-mix";

export function StemControls({ value, onChange, available, disabled = false }: {
  value: StemMix; onChange: (mix: Required<StemMix>) => void; available: boolean; disabled?: boolean;
}) {
  const mix = cleanStemMix(value);
  const enabled = stemNames.filter(name => mix.stems[name].enabled).length;
  return <fieldset className="stem-controls" disabled={disabled}>
    <legend>Reference mix</legend>
    <label>Source <select aria-label="Reference source" value={mix.reference_source}
      onChange={event => onChange({ ...mix, reference_source: event.target.value as "master" | "stems" })}>
      <option value="master">Master</option><option value="stems" disabled={!available}>Stems</option>
    </select></label>
    {available && mix.reference_source === "stems" && <div className="stem-levels">
      {stemNames.map(name => <div key={name} className="stem-level">
        <label><input type="checkbox" checked={mix.stems[name].enabled}
          disabled={enabled === 1 && mix.stems[name].enabled}
          onChange={event => onChange({ ...mix, stems: { ...mix.stems,
            [name]: { ...mix.stems[name], enabled: event.target.checked } } })} />
          {name === "guitar" ? "Guitars" : name[0].toUpperCase() + name.slice(1)}</label>
        <input type="range" min={0} max={1} step={.01} aria-label={`${name} stem volume`}
          value={mix.stems[name].volume} disabled={!mix.stems[name].enabled}
          onChange={event => onChange({ ...mix, stems: { ...mix.stems,
            [name]: { ...mix.stems[name], volume: Number(event.target.value) } } })} />
        <output>{Math.round(mix.stems[name].volume * 100)}%</output>
      </div>)}
      <small>Keep one stem enabled. Other includes piano.</small>
    </div>}
  </fieldset>;
}
