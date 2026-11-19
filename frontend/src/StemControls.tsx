import { Drum, Guitar, MicVocal, Piano } from "lucide-react";
import type { SVGProps } from "react";
import { changeStem, cleanStemMix, stemLabel, stemNames, type StemMix } from "./stem-mix";

type Controls = {
  value: StemMix;
  onChange: (mix: Required<StemMix>) => void;
  disabled?: boolean;
};

function BassGuitar(props: SVGProps<SVGSVGElement>) {
  return <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8"
    strokeLinecap="round" strokeLinejoin="round" {...props}>
    <path d="m13 15 7-9 1-3-3 1-7 9" />
    <path d="M11 13c-2-2-5-1-5 1-2 0-4 1-4 4 0 2 2 4 4 4 3 0 5-2 5-4 2 0 3-2 2-3" />
    <path d="m19 5 2 2M7 18l3-3" />
  </svg>;
}

const stemIcons = { vocals: MicVocal, guitar: Guitar, bass: BassGuitar, drums: Drum, other: Piano };

export function StemButtons({ value, onChange, disabled = false }: Controls) {
  const mix = cleanStemMix(value);
  const enabled = stemNames.filter(name => mix.stems[name].enabled).length;
  return <div className="stem-buttons" role="group" aria-label="Reference stems">
    {stemNames.map(name => {
      const Icon = stemIcons[name];
      const on = mix.stems[name].enabled;
      const last = on && enabled === 1;
      const label = stemLabel(name);
      return <button key={name} type="button" aria-label={label} aria-pressed={on} disabled={disabled || last}
        title={last ? `${label} · keep one stem enabled` : name === "other" ? "Other (includes piano)" : label}
        onClick={() => onChange(changeStem(mix, name, { enabled: !on }))}>
        <Icon aria-hidden="true" />
      </button>;
    })}
  </div>;
}

export function StemLevelControls({ value, onChange, disabled = false }: Controls) {
  const mix = cleanStemMix(value);
  return <fieldset className="stem-controls" disabled={disabled}>
    <legend>Stem levels</legend>
    <div className="stem-levels">
      {stemNames.map(name => <label key={name} className="stem-level">
        <span>{stemLabel(name)}</span>
        <input type="range" min={0} max={1} step={.01} aria-label={`${name} stem volume`}
          value={mix.stems[name].volume} disabled={!mix.stems[name].enabled}
          onChange={event => onChange(changeStem(mix, name, { volume: event.currentTarget.valueAsNumber }))} />
        <output>{Math.round(mix.stems[name].volume * 100)}%</output>
      </label>)}
    </div>
  </fieldset>;
}
