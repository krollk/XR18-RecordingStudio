export function VolumeSlider({ label, name, value, onChange, step = 0.05, disabled }: {
  label: string;
  name: string;
  value: number;
  onChange: (value: number) => void;
  step?: number;
  disabled?: boolean;
}) {
  const percent = `${Math.round(value * 100)}%`;
  return (
    <label className="song-volume-slider">
      <span>{label}</span>
      <input type="range" min={0} max={1} step={step}
        aria-label={name} aria-valuetext={percent} value={value} disabled={disabled}
        onChange={event => onChange(event.currentTarget.valueAsNumber)} />
      <span className="song-volume-value" aria-hidden="true">{percent}</span>
    </label>
  );
}
